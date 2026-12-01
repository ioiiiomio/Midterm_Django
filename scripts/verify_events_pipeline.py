"""Run in an isolated DB with a real Celery worker and Mailpit, never against production."""

import json
import os
import time
import urllib.request
from datetime import timedelta
from uuid import uuid4

import django


if os.environ.get("CAMPUS_VERIFY_EVENTS") != "1":
    raise SystemExit("Set CAMPUS_VERIFY_EVENTS=1 only in an isolated verification environment")
django.setup()

from django.utils import timezone  # noqa: E402

from apps.events.models import Event, EventRegistration, EventWaitlistEntry  # noqa: E402
from apps.events.services import cancel_registration, register_student  # noqa: E402
from apps.events.tasks import (  # noqa: E402
    notify_participants_event_changed,
    send_event_reminders,
    send_registration_confirmation,
)
from apps.users.models import Notification, NotificationDelivery, User  # noqa: E402
from apps.users.notification_tasks import deliver_notification  # noqa: E402


def mailpit() -> dict:
    url = os.environ.get("VERIFY_MAILPIT_URL", "http://mailpit:8025")
    with urllib.request.urlopen(url + "/api/v1/messages", timeout=10) as response:
        return json.load(response)


def until(predicate: object) -> None:
    deadline = time.monotonic() + 60
    while not predicate():
        if time.monotonic() >= deadline:
            raise AssertionError("Pipeline did not complete within 60 seconds")
        time.sleep(0.5)


baseline = mailpit()["total"]
suffix = uuid4().hex[:10]
users = [
    User.objects.create_user(
        email=f"{lang}-{suffix}@example.invalid", role="student", preferred_language=lang
    )
    for lang in ("en", "ru", "kk")
]
event = Event.objects.create(
    title="Multilingual verification " + suffix,
    description="Verification",
    date=timezone.now() + timedelta(hours=12),
    location="Hall",
    category="academic",
    capacity=3,
    organizer=users[0],
)
regs = [register_student(event.pk, user.pk) for user in users]
for reg in regs:
    send_registration_confirmation.delay(reg.pk).get(timeout=30)
fifo = Event.objects.create(
    title="FIFO verification " + suffix,
    description="Verification",
    date=timezone.now() + timedelta(hours=12),
    location="Hall",
    category="academic",
    capacity=1,
    organizer=users[0],
)
initial = register_student(fifo.pk, users[0].pk)
send_registration_confirmation.delay(initial.pk).get(timeout=30)
EventWaitlistEntry.objects.create(event=fifo, student=users[1], position=1)
EventWaitlistEntry.objects.create(event=fifo, student=users[2], position=2)
cancel_registration(fifo.pk, users[0].pk)
until(lambda: EventRegistration.objects.active().filter(event=fifo, student=users[1]).exists())
assert not EventRegistration.objects.active().filter(event=fifo, student=users[2]).exists()
event.location = "New hall"
event.save()
change = {"location": event.location, "revision": event.updated_at.isoformat()}
notify_participants_event_changed.delay(event.pk, change).get(timeout=30)
send_event_reminders.delay().get(timeout=30)
send_event_reminders.delay().get(timeout=30)
deliveries = NotificationDelivery.objects.filter(notification__user__in=users)
until(lambda: deliveries.count() == 13 and not deliveries.filter(sent_at=None).exists())
subjects = [
    Notification.objects.filter(user=user, delivery__dedup_key__startswith="events:registration:")
    .first()
    .title
    for user in users
]
assert len(set(subjects)) == 3, subjects
assert subjects[0] == "Event registration confirmed"
assert len(Notification.objects.filter(user__in=users)) == 13
before = mailpit()["total"]
assert before == baseline + 13, (before, baseline)
# Redeliver both producers and transport tasks: already sent recipients must remain unchanged.
notify_participants_event_changed.delay(event.pk, change).get(timeout=30)
send_event_reminders.delay().get(timeout=30)
for delivery in deliveries:
    deliver_notification.delay(delivery.pk).get(timeout=30)
assert mailpit()["total"] == before
print(
    json.dumps(
        {
            "status": "OK",
            "notifications": 13,
            "emails": 13,
            "languages": ["en", "ru", "kk"],
            "fifo_promotion": True,
            "retry_duplicates": 0,
            "subjects": subjects,
        },
        ensure_ascii=True,
    )
)
