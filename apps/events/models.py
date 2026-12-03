from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.urls import reverse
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

    title = models.CharField(_("title"), max_length=200)
    description = models.TextField(_("description"))
    date = models.DateTimeField(_("date"), db_index=True)
    location = models.CharField(_("location"), max_length=200)
    category = models.CharField(_("category"), max_length=20, choices=Category.choices)
    organizer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="organized_events",
        verbose_name=_("organizer"),
    )
    capacity = models.PositiveIntegerField(_("capacity"), validators=[MinValueValidator(1)])
    # Optional: the event is hosted by a student club
    club = models.ForeignKey(
        "clubs.Club",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="events",
        verbose_name=_("hosting club"),
    )
    # Set by the reminder task, so registrants get exactly one reminder
    reminder_sent_at = models.DateTimeField(
        _("reminder sent at"),
        null=True,
        blank=True,
        editable=False,
    )

    class Meta:
        ordering = ("date", "pk")
        verbose_name = _("Event")
        verbose_name_plural = _("Events")
        constraints = [
            models.CheckConstraint(
                condition=models.Q(capacity__gte=1), name="events_capacity_gte_1"
            ),
            models.CheckConstraint(
                condition=models.Q(category__in=["volunteering", "holidays", "academic", "campus"]),
                name="events_valid_category",
            ),
        ]

    def __str__(self) -> str:
        return self.title

    def get_absolute_url(self) -> str:
        return reverse("events:detail", kwargs={"pk": self.pk})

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
        Event, on_delete=models.CASCADE, related_name="registrations", verbose_name=_("event")
    )
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="event_registrations",
        verbose_name=_("student"),
    )
    registered_at = models.DateTimeField(_("registered at"), auto_now_add=True)
    # Marked by the organizer at the event (check-in)
    confirmation_sent_at = models.DateTimeField(null=True, blank=True, editable=False)
    reminder_sent_at = models.DateTimeField(null=True, blank=True, editable=False)
    attended = models.BooleanField(_("attended"), default=False)

    class Meta:
        ordering = ("registered_at", "pk")
        verbose_name = _("Event registration")
        verbose_name_plural = _("Event registrations")
        constraints = [
            models.UniqueConstraint(fields=("event", "student"), name="events_unique_student"),
        ]

    def __str__(self) -> str:
        return f"{self.student} - {self.event}"


class EventWaitlistEntry(AbstractBaseModel):
    """A student waiting for a seat at a full event. Lowest position is promoted first."""

    event = models.ForeignKey(
        Event, on_delete=models.CASCADE, related_name="waitlist", verbose_name=_("event")
    )
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="event_waitlist_entries",
        verbose_name=_("student"),
    )
    position = models.PositiveIntegerField(_("position"))

    class Meta:
        ordering = ("event", "position")
        constraints = [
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
