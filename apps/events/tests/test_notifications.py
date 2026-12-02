from datetime import timedelta
from unittest.mock import patch

from django.core import mail
from django.test import TestCase
from django.utils import timezone, translation

from apps.events.models import Event, EventRegistration
from apps.events.tasks import (
    notify_participants_event_changed,
    send_event_reminders,
    send_registration_confirmation,
)
from apps.users.models import Notification, NotificationDelivery, User
from apps.users.notification_tasks import deliver_notification


class EventNotificationTests(TestCase):
    def setUp(self) -> None:
        self.user = User.objects.create_user(email="one@kbtu.kz", preferred_language="ru")
        self.other = User.objects.create_user(email="two@kbtu.kz", preferred_language="kk")
        self.event = Event.objects.create(
            title="Campus talk",
            description="Talk",
            date=timezone.now() + timedelta(hours=12),
            location="Hall",
            category="academic",
            capacity=3,
            organizer=self.user,
        )
        self.one = EventRegistration.objects.create(event=self.event, student=self.user)
        self.two = EventRegistration.objects.create(event=self.event, student=self.other)

    def test_localized_confirmation_and_reminder_retry(self) -> None:
        with translation.override("en"):
            send_registration_confirmation(self.one.pk)
            send_registration_confirmation(self.one.pk)
            self.assertEqual(translation.get_language(), "en")
        send_event_reminders()
        send_event_reminders()
        self.assertEqual(Notification.objects.filter(user=self.user).count(), 2)
        self.assertEqual(Notification.objects.filter(user=self.other).count(), 1)
        self.assertNotEqual(
            Notification.objects.filter(user=self.user).last().title,
            Notification.objects.filter(user=self.other).last().title,
        )

    def test_broadcast_retry_skips_completed_recipients(self) -> None:
        from apps.users.notifications import notify

        calls = []

        def fail_second(user_id: int, kind: str, context: dict) -> object:
            calls.append(user_id)
            if len(calls) == 2:
                raise ConnectionError("simulated producer interruption")
            return notify(user_id, kind, context)

        change = {"location": "New hall", "revision": "revision-1"}
        with patch("apps.events.tasks.notify", side_effect=fail_second):
            with self.assertRaises(ConnectionError):
                notify_participants_event_changed.run(self.event.pk, change)
        notify_participants_event_changed.run(self.event.pk, change)
        notify_participants_event_changed.run(self.event.pk, change)
        self.assertEqual(Notification.objects.count(), 2)
        for delivery in NotificationDelivery.objects.all():
            deliver_notification.run(delivery.pk)
            deliver_notification.run(delivery.pk)
        self.assertEqual(len(mail.outbox), 2)
