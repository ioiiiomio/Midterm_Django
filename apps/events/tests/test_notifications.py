from datetime import timedelta
from smtplib import SMTPException
from unittest.mock import patch

from django.core import mail
from django.test import TestCase
from django.utils import timezone, translation

from apps.events.models import Event, EventRegistration
from apps.events.tasks import (
    KIND_CHANGED,
    notify_participants_event_changed,
    send_event_notification,
    send_event_reminders,
    send_registration_confirmation,
)
from apps.users.models import Notification, User
from apps.users.tests.helpers import CeleryEagerMixin


class EventNotificationTests(CeleryEagerMixin, TestCase):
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
            send_registration_confirmation(self.one.pk)  # second run: flag already set
            send_registration_confirmation(self.two.pk)
            self.assertEqual(translation.get_language(), "en")
        for _ in range(2):
            with self.captureOnCommitCallbacks(execute=True):
                send_event_reminders()
        # each user: one confirmation + one reminder, despite running everything twice
        self.assertEqual(Notification.objects.filter(user=self.user).count(), 2)
        self.assertEqual(Notification.objects.filter(user=self.other).count(), 2)
        self.assertEqual(len(mail.outbox), 4)
        # ru vs kk: same kind, different language
        self.assertNotEqual(
            Notification.objects.filter(user=self.user).last().title,
            Notification.objects.filter(user=self.other).last().title,
        )

    def test_change_fans_out_one_task_per_participant(self) -> None:
        change = {"location": "New hall", "revision": "revision-1"}
        with patch("apps.events.tasks.send_event_notification.delay") as delay:
            told = notify_participants_event_changed(self.event.pk, change)
        self.assertEqual(told, 2)
        self.assertEqual(
            sorted(call.args[0] for call in delay.call_args_list),
            sorted([self.user.pk, self.other.pk]),
        )
        for call in delay.call_args_list:
            self.assertEqual(call.args[1:], (KIND_CHANGED, self.event.pk, change))

    def test_failed_email_retries_only_that_recipient(self) -> None:
        """SMTP fails for one participant: their row is rolled back (the retry
        recreates it once), the other participant is untouched."""
        change = {"location": "New hall"}
        with patch("apps.users.notifications.send_mail", side_effect=SMTPException("down")):
            with self.assertRaises(SMTPException):
                send_event_notification.run(self.user.pk, KIND_CHANGED, self.event.pk, change)
        self.assertFalse(Notification.objects.filter(user=self.user).exists())

        send_event_notification.run(self.other.pk, KIND_CHANGED, self.event.pk, change)
        send_event_notification.run(self.user.pk, KIND_CHANGED, self.event.pk, change)  # retry
        self.assertEqual(Notification.objects.filter(user=self.user).count(), 1)
        self.assertEqual(Notification.objects.filter(user=self.other).count(), 1)
        self.assertEqual(len(mail.outbox), 2)

    def test_deleted_event_notification_is_skipped(self) -> None:
        event_id = self.event.pk
        self.event.delete()
        send_event_notification.run(self.user.pk, KIND_CHANGED, event_id)
        self.assertFalse(Notification.objects.exists())
