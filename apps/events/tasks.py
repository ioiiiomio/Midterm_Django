"""Notifications require the team lead's apps.users.notifications.notify helper."""

from datetime import timedelta
from importlib.util import find_spec
from smtplib import SMTPException
from typing import Any

from celery import shared_task
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import transaction
from django.utils import timezone

from .models import Event, EventRegistration, EventWaitlistEntry
from .services import lock_event, register_student


def notifications_ready() -> bool:
    return find_spec("apps.users.notifications") is not None


def notify(user_id: int, kind: str, context: dict) -> Any:
    if not notifications_ready():
        raise ImproperlyConfigured("Blocked by platform task 0.10: notifications helper")
    from apps.users.notifications import notify as shared_notify

    return shared_notify(user_id, kind, context)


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
        notify(reg.student_id, "event_registration", {"event_id": reg.event_id})
        reg.confirmation_sent_at = timezone.now()
        reg.save(update_fields=["confirmation_sent_at"])


@shared_task(autoretry_for=(SMTPException,), retry_backoff=True, max_retries=3)
def notify_participants_event_changed(event_id: int, change: dict) -> None:
    # Deleted events must still notify their registrants.
    for reg in EventRegistration.objects.active().filter(event_id=event_id):
        notify(reg.student_id, "event_changed", {"event_id": event_id, "change": change})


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
            if not entry.student.is_active or entry.student.deleted_at:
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
            if notifications_ready():
                transaction.on_commit(lambda: notify_waitlist_promotion.delay(entry.pk))
            break


@shared_task(autoretry_for=(SMTPException,), retry_backoff=True, max_retries=3)
def notify_waitlist_promotion(entry_id: int) -> None:
    entry = EventWaitlistEntry.objects.get(pk=entry_id)
    notify(entry.student_id, "event_waitlist_promotion", {"event_id": entry.event_id})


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
                notify(reg.student_id, "event_reminder", {"event_id": event_id})
                reg.reminder_sent_at = timezone.now()
                reg.save(update_fields=["reminder_sent_at"])
            event.reminder_sent_at = timezone.now()
            event.save(update_fields=["reminder_sent_at"])
