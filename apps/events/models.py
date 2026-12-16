from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.abstracts.models import AbstractBaseModel


class Event(AbstractBaseModel):
    """A campus activity owned by its organizer."""

    class Category(models.TextChoices):
        VOLUNTEERING = "volunteering", _("Volunteering")
        HOLIDAYS = "holidays", _("Holidays")
        ACADEMIC = "academic", _("Academic Events")
        CAMPUS = "campus", _("Campus Activities")

    title = models.CharField(
        _("title"),
        max_length=200,
        help_text=_("Short name shown in the event list."),
    )
    description = models.TextField(
        _("description"),
        help_text=_("What happens at the event and what to bring."),
    )
    # db_index: every list is sorted by date; upcoming and the reminder task filter by it
    date = models.DateTimeField(
        _("date"),
        db_index=True,
        help_text=_("When the event starts. Registration closes at this time."),
    )
    location = models.CharField(
        _("location"),
        max_length=200,
        help_text=_("Room or place on campus."),
    )
    category = models.CharField(
        _("category"),
        max_length=20,
        choices=Category.choices,
        help_text=_("Used to filter the event list."),
    )
    organizer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="organized_events",
        verbose_name=_("organizer"),
        help_text=_("User who created the event. Can edit it and check people in."),
    )
    capacity = models.PositiveIntegerField(
        _("capacity"),
        validators=[MinValueValidator(1)],
        help_text=_("Number of seats. When they are taken, students join the waitlist."),
    )
    club = models.ForeignKey(
        "clubs.Club",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="events",
        verbose_name=_("hosting club"),
        help_text=_("Optional: the student club that hosts the event."),
    )
    reminder_sent_at = models.DateTimeField(
        _("reminder sent at"),
        null=True,
        blank=True,
        editable=False,
        help_text=_("Set by the reminder task, so nobody is reminded twice."),
    )

    class Meta:
        ordering = ("date", "pk")
        verbose_name = _("Event")
        verbose_name_plural = _("Events")
        indexes = [
            # ?category= sorted by date
            models.Index(fields=("category", "date"), name="events_event_category_date_idx"),
            # "organized by me" sorted by date
            models.Index(fields=("organizer", "date"), name="events_event_organizer_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(title="") & ~models.Q(location=""),
                name="events_title_location_not_blank",
            ),
            models.CheckConstraint(
                condition=models.Q(capacity__gte=1), name="events_capacity_gte_1"
            ),
            models.CheckConstraint(
                # Meta can't see Event.Category, so the values are listed here
                condition=models.Q(category__in=["volunteering", "holidays", "academic", "campus"]),
                name="events_valid_category",
            ),
        ]

    def __str__(self) -> str:
        return self.title

    def clean(self) -> None:
        super().clean()
        previous = Event.objects.filter(pk=self.pk).first() if self.pk else None
        if self.date and (previous is None or self.date != previous.date):
            if self.date <= timezone.now():
                raise ValidationError({"date": _("Choose a future date and time.")})
        if self.pk and self.capacity is not None and self.capacity < self.registration_count:
            raise ValidationError(
                {"capacity": _("Capacity cannot be below the participant count.")}
            )

    @property
    def registration_count(self) -> int:
        return self.registrations.active().count()

    @property
    def available_spots(self) -> int:
        return max(0, self.capacity - self.registration_count)

    @property
    def has_started(self) -> bool:
        return self.date <= timezone.now()


class EventRegistration(AbstractBaseModel):
    """One student's place; cancellation uses the shared soft-delete flag."""

    event = models.ForeignKey(
        Event,
        on_delete=models.CASCADE,
        related_name="registrations",
        verbose_name=_("event"),
        help_text=_("Event the student goes to."),
    )
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="event_registrations",
        verbose_name=_("student"),
        help_text=_("Student who takes the seat."),
    )
    registered_at = models.DateTimeField(
        _("registered at"),
        auto_now_add=True,
        help_text=_("Updated when the student cancels and registers again."),
    )
    confirmation_sent_at = models.DateTimeField(
        _("confirmation sent at"),
        null=True,
        blank=True,
        editable=False,
        help_text=_("Set by the confirmation task, so the email goes out once."),
    )
    reminder_sent_at = models.DateTimeField(
        _("reminder sent at"),
        null=True,
        blank=True,
        editable=False,
        help_text=_("Set by the reminder task, so nobody is reminded twice."),
    )
    attended = models.BooleanField(
        _("attended"),
        default=False,
        help_text=_("Marked by the organizer at the event (check-in)."),
    )

    class Meta:
        ordering = ("registered_at", "pk")
        verbose_name = _("Event registration")
        verbose_name_plural = _("Event registrations")
        # Partial: cancelled registrations stay in the table but not in these indexes
        indexes = [
            # participants of an event and the count behind available_spots
            models.Index(
                fields=("event", "registered_at"),
                condition=models.Q(deleted_at__isnull=True),
                name="events_reg_event_active_idx",
            ),
            # "my registrations"
            models.Index(
                fields=("student", "registered_at"),
                condition=models.Q(deleted_at__isnull=True),
                name="events_reg_student_active_idx",
            ),
        ]
        constraints = [
            # One row per pair: cancelling soft-deletes it, registering again restores it
            models.UniqueConstraint(fields=("event", "student"), name="events_unique_student"),
        ]

    def __str__(self) -> str:
        return f"{self.student} - {self.event}"


class EventWaitlistEntry(AbstractBaseModel):
    """A student waiting for a seat at a full event. Lowest position is promoted first."""

    event = models.ForeignKey(
        Event,
        on_delete=models.CASCADE,
        related_name="waitlist",
        verbose_name=_("event"),
        help_text=_("Full event the student is waiting for."),
    )
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="event_waitlist_entries",
        verbose_name=_("student"),
        help_text=_("Student who waits for a seat."),
    )
    position = models.PositiveIntegerField(
        _("position"),
        validators=[MinValueValidator(1)],
        help_text=_("Place in the queue. The lowest position gets a free seat first."),
    )

    class Meta:
        ordering = ("event", "position")
        # No extra indexes: the unique (event, position) below already serves the queue
        constraints = [
            models.CheckConstraint(
                condition=models.Q(position__gte=1), name="events_waitlist_position_gte_1"
            ),
            models.UniqueConstraint(
                fields=("event", "student"), name="events_unique_waitlist_student"
            ),
            models.UniqueConstraint(
                fields=("event", "position"), name="events_unique_waitlist_position"
            ),
        ]
        verbose_name = _("Waitlist entry")
        verbose_name_plural = _("Waitlist entries")

    def __str__(self) -> str:
        return f"#{self.position} {self.student} - {self.event}"

    @classmethod
    def next_position(cls, event: Event) -> int:
        """Call inside the event lock (services.lock_event), like registrations do.

        Counts soft-deleted entries too, so a position is never reused.
        """
        last = cls.objects.filter(event=event).aggregate(models.Max("position"))["position__max"]
        return (last or 0) + 1
