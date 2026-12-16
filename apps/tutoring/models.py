from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import (
    BooleanField,
    CharField,
    CheckConstraint,
    DateTimeField,
    DecimalField,
    ForeignKey,
    ManyToManyField,
    OneToOneField,
    PositiveSmallIntegerField,
    Q,
    TextChoices,
    TextField,
    UniqueConstraint,
)
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.abstracts.models import AbstractBaseModel
from apps.users.models import User


class Subject(AbstractBaseModel):
    """Study subject shared by the whole project (tutoring sessions, library resources)."""

    name = CharField(
        max_length=100,
        unique=True,
        help_text=_("The unique display name of this subject."),
    )
    description = TextField(blank=True, help_text=_("A short description of the subject."))

    class Meta:
        ordering = ("name",)
        verbose_name = _("tutoring subject")
        verbose_name_plural = _("tutoring subjects")
        constraints = [
            CheckConstraint(condition=~Q(name=""), name="tutoring_subject_name_nonblank"),
        ]

    def __str__(self) -> str:
        return self.name


class TutorProfile(AbstractBaseModel):
    user = OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="tutor_profile",
        help_text=_("The account that owns this tutor profile."),
    )
    headline = CharField(max_length=160, help_text=_("A short introduction shown in tutor search."))
    bio = TextField(blank=True, help_text=_("Details about the tutor and their teaching style."))
    subjects = ManyToManyField(
        Subject,
        related_name="tutors",
        help_text=_("Subjects this tutor can teach."),
    )
    hourly_rate = DecimalField(
        max_digits=8,
        decimal_places=2,
        validators=(MinValueValidator(0),),
        help_text=_("Hourly tutoring rate in the project's currency."),
    )
    years_experience = PositiveSmallIntegerField(
        default=0,
        help_text=_("Whole years of tutoring or teaching experience."),
    )
    is_available = BooleanField(
        default=True,
        help_text=_("Whether students can find and book this tutor."),
    )

    class Meta:
        ordering = ("user__first_name", "user__last_name", "id")
        verbose_name = _("tutor profile")
        verbose_name_plural = _("tutor profiles")
        indexes = [
            models.Index(
                fields=("is_available", "deleted_at"),
                name="tut_prof_avail_del_idx",
            )
        ]
        constraints = [
            CheckConstraint(condition=~Q(headline=""), name="tutoring_profile_headline_nonblank"),
            CheckConstraint(condition=Q(hourly_rate__gte=0), name="tutoring_rate_nonnegative"),
        ]

    def clean(self) -> None:
        if self.user_id and self.user.role != "tutor":
            raise ValidationError(
                {"user": _("Only users with the tutor role can have a tutor profile.")}
            )

    def __str__(self) -> str:
        return f"{self.user.full_name} - {self.headline}"


class TutoringSession(AbstractBaseModel):
    tutor = ForeignKey(
        TutorProfile,
        on_delete=models.PROTECT,
        related_name="sessions",
        help_text=_("Tutor who hosts this session."),
    )
    subject = ForeignKey(
        Subject,
        on_delete=models.PROTECT,
        related_name="sessions",
        help_text=_("Subject covered by the session."),
    )
    title = CharField(max_length=160, help_text=_("A concise title for the session."))
    description = TextField(blank=True, help_text=_("Topics and preparation details for students."))
    starts_at = DateTimeField(help_text=_("Session start time, including timezone."))
    ends_at = DateTimeField(help_text=_("Session end time, later than the start time."))
    location = CharField(
        max_length=200,
        blank=True,
        help_text=_("Room or online meeting location."),
    )
    meeting_url = CharField(
        max_length=500,
        blank=True,
        help_text=_("Private meeting link shown only to the tutor and confirmed students."),
    )
    capacity = PositiveSmallIntegerField(
        default=1,
        validators=(MinValueValidator(1),),
        help_text=_("Maximum number of confirmed student bookings."),
    )
    is_cancelled = BooleanField(
        default=False,
        help_text=_("Whether the session has been cancelled."),
    )
    # Set by the reminder task, so a session reminder is never sent twice
    reminder_sent_at = DateTimeField(
        verbose_name=_("reminder sent at"),
        null=True,
        blank=True,
        editable=False,
        help_text=_("Internal timestamp used to avoid sending the reminder twice."),
    )

    class Meta:
        ordering = ("starts_at", "id")
        verbose_name = _("tutoring session")
        verbose_name_plural = _("tutoring sessions")
        indexes = [
            models.Index(fields=("starts_at", "is_cancelled"), name="tut_sess_start_cancel_idx"),
            models.Index(fields=("tutor", "starts_at"), name="tut_sess_tutor_start_idx"),
            models.Index(fields=("subject", "starts_at"), name="tut_sess_subj_start_idx"),
        ]
        constraints = [
            CheckConstraint(
                condition=Q(ends_at__gt=models.F("starts_at")),
                name="tutoring_session_end_after_start",
            ),
            CheckConstraint(
                condition=Q(capacity__gte=1),
                name="tutoring_session_capacity_positive",
            ),
            CheckConstraint(condition=~Q(title=""), name="tutoring_session_title_nonblank"),
        ]

    def clean(self) -> None:
        errors: dict[str, str] = {}
        if self.starts_at and self.starts_at <= timezone.now() and not self.is_cancelled:
            errors["starts_at"] = _("A tutoring session must start in the future.")
        if self.starts_at and self.ends_at and self.ends_at <= self.starts_at:
            errors["ends_at"] = _("The end time must be after the start time.")
        if self.tutor_id and self.subject_id:
            if not self.tutor.subjects.filter(pk=self.subject_id).exists():
                errors["subject"] = _("Choose a subject taught by this tutor.")
        if self.tutor_id and self.starts_at and self.ends_at:
            conflicts = TutoringSession.objects.active().filter(
                tutor_id=self.tutor_id,
                is_cancelled=False,
                starts_at__lt=self.ends_at,
                ends_at__gt=self.starts_at,
            )
            if self.pk:
                conflicts = conflicts.exclude(pk=self.pk)
            if conflicts.exists():
                errors["starts_at"] = _(
                    "This time overlaps another session on the tutor's schedule."
                )
        if errors:
            raise ValidationError(errors)

    def __str__(self) -> str:
        return f"{self.title} ({self.starts_at:%Y-%m-%d %H:%M})"


class Booking(AbstractBaseModel):
    class Status(TextChoices):
        CONFIRMED = "confirmed", _("Confirmed")
        CANCELLED = "cancelled", _("Cancelled")

    student = ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="tutoring_bookings",
        help_text=_("Student who reserved a place."),
    )
    session = ForeignKey(
        TutoringSession,
        on_delete=models.PROTECT,
        related_name="bookings",
        help_text=_("Tutoring session being booked."),
    )
    status = CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.CONFIRMED,
        help_text=_("Current state of the booking."),
    )
    # Set by the review-request task after the session ends, so the student is asked once
    review_requested_at = DateTimeField(
        verbose_name=_("review requested at"),
        null=True,
        blank=True,
        editable=False,
        help_text=_("Internal timestamp used to avoid duplicate review requests."),
    )

    class Meta:
        ordering = ("session__starts_at", "id")
        verbose_name = _("tutoring booking")
        verbose_name_plural = _("tutoring bookings")
        indexes = [
            models.Index(fields=("student", "status"), name="tut_book_student_status_idx"),
            models.Index(fields=("session", "status"), name="tut_book_session_status_idx"),
        ]
        constraints = [
            UniqueConstraint(fields=("student", "session"), name="tutoring_unique_student_session"),
            CheckConstraint(
                condition=Q(status__in=("confirmed", "cancelled")),
                name="tutoring_booking_status_valid",
            ),
        ]

    def clean(self) -> None:
        if self.status != self.Status.CONFIRMED or not self.session_id or not self.student_id:
            return

        errors: dict[str, str] = {}
        session = self.session
        if self.student.role != "student":
            errors["student"] = _("Only students can book tutoring sessions.")
        if session.tutor.user_id == self.student_id:
            errors["student"] = _("Tutors cannot book their own sessions.")
        if session.is_cancelled or session.deleted_at is not None:
            errors["session"] = _("This tutoring session is no longer available.")
        if not session.tutor.is_available:
            errors["session"] = _("This tutor is not accepting bookings right now.")
        if session.starts_at <= timezone.now():
            errors["session"] = _("Only future tutoring sessions can be booked.")

        overlapping = (
            Booking.objects.active()
            .filter(
                student_id=self.student_id,
                status=self.Status.CONFIRMED,
                session__starts_at__lt=session.ends_at,
                session__ends_at__gt=session.starts_at,
                session__is_cancelled=False,
                session__in=TutoringSession.objects.active(),
            )
            .exclude(session_id=session.pk)
        )
        if self.pk:
            overlapping = overlapping.exclude(pk=self.pk)
        if overlapping.exists():
            errors["session"] = _("You already have a booking that overlaps this time.")

        seats_taken = Booking.objects.active().filter(
            session_id=session.pk,
            status=self.Status.CONFIRMED,
        )
        if self.pk:
            seats_taken = seats_taken.exclude(pk=self.pk)
        if seats_taken.count() >= session.capacity:
            errors["session"] = _("This tutoring session is full.")

        if errors:
            raise ValidationError(errors)

    def __str__(self) -> str:
        return f"{self.student} - {self.session} ({self.get_status_display()})"


class Review(AbstractBaseModel):
    booking = OneToOneField(
        Booking,
        on_delete=models.CASCADE,
        related_name="review",
        help_text=_("Confirmed, completed booking being reviewed."),
    )
    rating = PositiveSmallIntegerField(
        validators=(MinValueValidator(1), MaxValueValidator(5)),
        help_text=_("Whole-number rating from 1 to 5."),
    )
    comment = TextField(blank=True, help_text=_("Optional feedback for the tutor."))

    class Meta:
        ordering = ("-created_at", "-id")
        verbose_name = _("tutoring review")
        verbose_name_plural = _("tutoring reviews")
        indexes = [models.Index(fields=("rating", "created_at"), name="tut_review_rating_date_idx")]
        constraints = [
            CheckConstraint(
                condition=Q(rating__gte=1, rating__lte=5),
                name="tutoring_review_rating_range",
            ),
        ]

    @property
    def student(self) -> User:
        return self.booking.student

    @property
    def tutor(self) -> TutorProfile:
        return self.booking.session.tutor

    def clean(self) -> None:
        if not self.booking_id:
            return
        if self.booking.status != Booking.Status.CONFIRMED:
            raise ValidationError(
                {"booking": _("Only completed, confirmed sessions can be reviewed.")}
            )
        if self.booking.session.ends_at > timezone.now():
            raise ValidationError(
                {"booking": _("A review can be submitted after the session ends.")}
            )
        if self.booking.student.role != "student":
            raise ValidationError({"booking": _("Only students can review tutoring sessions.")})

    def __str__(self) -> str:
        return f"{self.rating}/5 for {self.booking.session.tutor}"
