"""Notifications require the team lead's apps.users.notifications.notify helper."""

from datetime import timedelta
from smtplib import SMTPException

from celery import shared_task
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.users.notifications import notify

from .models import Event, EventRegistration, EventWaitlistEntry
from .services import lock_event, register_student


def event_context(event: Event, key: str) -> dict:
    return {
        "event_id": event.pk,
        "title": event.title,
        "date": timezone.localtime(event.date),
        "location": event.location,
        "app": "events",
        "_dedup_key": key,
    }


@shared_task(autoretry_for=(SMTPException,), retry_backoff=True, max_retries=3)
def send_registration_confirmation(registration_id: int) -> None:
    with transaction.atomic():
        reg = (
            EventRegistration.objects.active()
            .select_for_update()
            .filter(pk=registration_id, event__in=Event.objects.active())
            .first()
        )
        if not reg or reg.confirmation_sent_at:
            return
        notify(
            reg.student_id,
            "event_registration",
            event_context(
                reg.event, f"events:registration:{reg.pk}:{reg.registered_at.isoformat()}"
            ),
        )
        reg.confirmation_sent_at = timezone.now()
        reg.save(update_fields=["confirmation_sent_at"])


@shared_task(autoretry_for=(SMTPException,), retry_backoff=True, max_retries=3)
def notify_participants_event_changed(event_id: int, change: dict) -> None:
    # Snapshot identifies the business change independently of Celery task IDs.
    import hashlib
    import json

    revision = hashlib.sha256(json.dumps(change, sort_keys=True).encode()).hexdigest()
    event = Event.objects.get(pk=event_id)
    for reg in EventRegistration.objects.active().filter(event_id=event_id):
        context = event_context(event, f"events:change:{event_id}:{revision}:{reg.student_id}")
        context["change"] = change
        notify(reg.student_id, "event_changed", context)


@shared_task
def promote_from_waitlist(event_id: int) -> None:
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


@shared_task(autoretry_for=(SMTPException,), retry_backoff=True, max_retries=3)
def notify_waitlist_promotion(entry_id: int) -> None:
    entry = EventWaitlistEntry.objects.get(pk=entry_id)
    notify(
        entry.student_id,
        "event_waitlist_promotion",
        event_context(entry.event, f"events:promotion:{entry.pk}:{entry.position}"),
    )


@shared_task(autoretry_for=(SMTPException,), retry_backoff=True, max_retries=3)
def send_event_reminders() -> None:
    now = timezone.now()
    ids = (
        Event.objects.active()
        .filter(date__gt=now, date__lte=now + timedelta(hours=24), reminder_sent_at=None)
        .values_list("pk", flat=True)
    )
    for event_id in list(ids):
        with transaction.atomic():
            event = lock_event(event_id)
            if event.reminder_sent_at:
                continue
            for reg in event.registrations.active().filter(reminder_sent_at=None):
                notify(
                    reg.student_id,
                    "event_reminder",
                    event_context(event, f"events:reminder:{event_id}:{reg.student_id}"),
                )
                reg.reminder_sent_at = timezone.now()
                reg.save(update_fields=["reminder_sent_at"])
            event.reminder_sent_at = timezone.now()
            event.save(update_fields=["reminder_sent_at"])
