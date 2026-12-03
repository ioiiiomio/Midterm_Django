"""Celery tasks of the events app (task 2.5).

On demand (started with transaction.on_commit from apps/events/signals.py):
- send_registration_confirmation: after a successful register
- notify_participants_event_changed: organizer changed date/location or deleted the event
- promote_from_waitlist: a seat was freed, the first waitlisted student gets it

Periodic (CELERY_BEAT_SCHEDULE in settings/base.py):
- send_event_reminders: every 15 min, events starting in the next 24 h

Every notification goes through apps.users.notifications.notify(): an in-app row
plus an email in the recipient's language. Tasks that notify many people fan out
one send_event_notification task per recipient, so an SMTP error retries only that
one email instead of notifying everyone a second time.
"""

from datetime import timedelta
from smtplib import SMTPException

from celery import shared_task
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.users.notifications import notify

from .models import Event, EventRegistration, EventWaitlistEntry
from .services import lock_event, register_student


EMAIL_TASK_OPTIONS = {
    "autoretry_for": (SMTPException, ConnectionError),
    "retry_backoff": True,  # 1 s, 2 s, 4 s
    "max_retries": 3,
}

# notify() kinds -> templates apps/events/templates/emails/events/<name>.txt
KIND_REGISTRATION = "events/registration"
KIND_CHANGED = "events/changed"
KIND_REMINDER = "events/reminder"
KIND_PROMOTION = "events/waitlist_promotion"


def event_context(event: Event) -> dict:
    return {
        "event_id": event.pk,
        "title": event.title,
        "date": timezone.localtime(event.date),
        "location": event.location,
    }


@shared_task(**EMAIL_TASK_OPTIONS)
def send_event_notification(
    user_id: int, kind: str, event_id: int, change: dict | None = None
) -> None:
    """One notification to one user. The context is built here from ids, so the
    date is rendered in the recipient's language and nothing big goes through Redis."""
    event = Event.objects.filter(pk=event_id).first()
    if event is None:
        return
    context = event_context(event)
    if change:
        context["change"] = change
    notify(user_id, kind, context)


@shared_task(**EMAIL_TASK_OPTIONS)
def send_registration_confirmation(registration_id: int) -> None:
    """Row + email + confirmation_sent_at in one transaction: an SMTP error rolls
    all three back and the retry starts clean; a second run finds the flag set."""
    with transaction.atomic():
        reg = (
            EventRegistration.objects.active()
            .select_for_update()
            .select_related("event")
            .filter(pk=registration_id, event__in=Event.objects.active())
            .first()
        )
        if not reg or reg.confirmation_sent_at:
            return
        notify(reg.student_id, KIND_REGISTRATION, event_context(reg.event))
        reg.confirmation_sent_at = timezone.now()
        reg.save(update_fields=["confirmation_sent_at"])


@shared_task
def notify_participants_event_changed(event_id: int, change: dict) -> int:
    """Registered students must know their plans changed. Returns how many were told."""
    student_ids = list(
        EventRegistration.objects.active()
        .filter(event_id=event_id)
        .values_list("student_id", flat=True)
    )
    for student_id in student_ids:
        send_event_notification.delay(student_id, KIND_CHANGED, event_id, change)
    return len(student_ids)


@shared_task
def promote_from_waitlist(event_id: int) -> None:
    """A freed seat goes to the next person instead of staying empty."""
    with transaction.atomic():
        if not Event.objects.active().filter(pk=event_id).exists():
            return
        event = lock_event(event_id)
        if event.has_started or not event.available_spots:
            return
        entries = EventWaitlistEntry.objects.active().filter(event=event).order_by("position")
        for entry in entries:
            if (
                not entry.student.is_active
                or entry.student.deleted_at
                or entry.student.role != "student"
            ):
                entry.soft_delete()
                continue
            try:
                register_student(event.pk, entry.student_id)
            except ValidationError:
                # A registered student has no further claim on the queue.
                if event.registrations.active().filter(student_id=entry.student_id).exists():
                    entry.soft_delete()
                    continue
                raise
            entry.soft_delete()
            transaction.on_commit(
                lambda entry_id=entry.pk: notify_waitlist_promotion.delay(entry_id)
            )
            break


@shared_task(**EMAIL_TASK_OPTIONS)
def notify_waitlist_promotion(entry_id: int) -> None:
    entry = EventWaitlistEntry.objects.select_related("event").get(pk=entry_id)
    notify(entry.student_id, KIND_PROMOTION, event_context(entry.event))


@shared_task
def send_event_reminders() -> int:
    """Every 15 min: events starting in the next 24 h get one reminder per registrant.

    reminder_sent_at is set in the same transaction that queues the emails
    (on_commit), so running the task twice never reminds anyone twice.
    Returns how many reminders were queued.
    """
    now = timezone.now()
    ids = list(
        Event.objects.active()
        .filter(date__gt=now, date__lte=now + timedelta(hours=24), reminder_sent_at=None)
        .values_list("pk", flat=True)
    )
    queued = 0
    for event_id in ids:
        with transaction.atomic():
            event = lock_event(event_id)
            if event.reminder_sent_at:
                continue
            sent_at = timezone.now()
            for reg in event.registrations.active().filter(reminder_sent_at=None):
                reg.reminder_sent_at = sent_at
                reg.save(update_fields=["reminder_sent_at"])
                transaction.on_commit(
                    lambda student_id=reg.student_id, event_id=event.pk: (
                        send_event_notification.delay(student_id, KIND_REMINDER, event_id)
                    )
                )
                queued += 1
            event.reminder_sent_at = sent_at
            event.save(update_fields=["reminder_sent_at"])
    return queued
