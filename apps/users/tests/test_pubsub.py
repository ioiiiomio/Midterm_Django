"""Redis pub/sub for notifications (E3-11)."""

import json
from io import StringIO
from unittest.mock import MagicMock, patch

from django.core.management import CommandError, call_command
from django.db import transaction
from django.test import TestCase
from django_redis import get_redis_connection
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError

from apps.abstracts.testing import RedisTestMixin
from apps.users.models import Notification, User
from apps.users.notifications import notify
from apps.users.pubsub import channel_name, subscribe
from apps.users.tests.helpers import make_user


COMMAND = "apps.users.management.commands.listen_notifications"


class PublishTests(RedisTestMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.user = make_user(preferred_language=User.Language.RU)
        self.pubsub = subscribe(self.user.pk)
        self.addCleanup(self.pubsub.close)

    def received(self) -> list[dict]:
        """Everything published so far. Reads up to a marker sent last, so the result
        doesn't depend on how fast Redis is."""
        get_redis_connection("default").publish(channel_name(self.user.pk), '"end"')
        messages = []
        while True:
            message = self.pubsub.get_message(timeout=5)
            self.assertIsNotNone(message, "The marker never arrived")
            data = json.loads(message["data"])
            if data == "end":
                return messages
            messages.append(data)

    def test_notify_reaches_the_subscriber(self) -> None:
        with self.captureOnCommitCallbacks(execute=True):
            notification = notify(self.user.pk, "users/welcome", email=False)

        self.assertEqual(
            self.received(),
            [
                {
                    "id": notification.pk,
                    "kind": "system",
                    "title": "Добро пожаловать в KBTU CampusHub",
                }
            ],
        )

    def test_rows_created_without_notify_are_published_too(self) -> None:
        """Clubs, library and tutoring create Notification rows themselves."""
        with self.captureOnCommitCallbacks(execute=True):
            Notification.objects.create(
                user=self.user, title="New join request", kind=Notification.Kind.CLUBS
            )

        self.assertEqual([message["kind"] for message in self.received()], ["clubs"])

    def test_other_users_notifications_are_not_received(self) -> None:
        with self.captureOnCommitCallbacks(execute=True):
            Notification.objects.create(user=make_user("other@kbtu.kz"), title="Not yours")

        self.assertEqual(self.received(), [])

    def test_reading_a_notification_publishes_nothing(self) -> None:
        notification = Notification.objects.create(user=self.user, title="Hi")

        with self.captureOnCommitCallbacks(execute=True):
            notification.mark_read()

        self.assertEqual(self.received(), [])

    def test_a_rolled_back_notification_is_not_published(self) -> None:
        with self.captureOnCommitCallbacks(execute=True):
            with self.assertRaises(ValueError), transaction.atomic():
                Notification.objects.create(user=self.user, title="Never saved")
                raise ValueError

        self.assertEqual(self.received(), [])


class RedisDownTests(TestCase):
    def test_the_notification_is_saved_anyway(self) -> None:
        user = make_user()
        connection = MagicMock()
        connection.publish.side_effect = RedisConnectionError

        with (
            patch("apps.users.pubsub.get_redis_connection", return_value=connection),
            self.assertLogs("apps.users.pubsub", "WARNING"),
            self.captureOnCommitCallbacks(execute=True),
        ):
            notify(user.pk, "users/welcome", email=False)

        connection.publish.assert_called_once()
        self.assertEqual(Notification.objects.filter(user=user).count(), 1)

    def test_subscribe_fails_when_redis_does_not_confirm(self) -> None:
        connection = MagicMock()
        connection.pubsub.return_value.get_message.return_value = None

        with patch("apps.users.pubsub.get_redis_connection", return_value=connection):
            with self.assertRaises(RedisTimeoutError):
                subscribe(1)

        connection.pubsub.return_value.close.assert_called_once()


class ListenCommandTests(TestCase):
    def setUp(self) -> None:
        self.user = make_user()

    def listen(self, user: object) -> str:
        """Run the command with one message waiting, then press Ctrl+C."""

        def messages() -> object:
            yield {"data": b'{"id": 1, "kind": "events", "title": "Event reminder"}'}
            raise KeyboardInterrupt

        pubsub = MagicMock()
        pubsub.__enter__.return_value.listen.side_effect = messages
        out = StringIO()
        with patch(f"{COMMAND}.subscribe", return_value=pubsub) as subscribed:
            call_command("listen_notifications", user=str(user), stdout=out)
        subscribed.assert_called_once_with(self.user.pk)
        return out.getvalue()

    def test_prints_notifications_until_stopped(self) -> None:
        for user in (self.user.pk, "STUDENT@kbtu.kz"):
            with self.subTest(user=user):
                output = self.listen(user)

                self.assertIn(f"Listening to notifications:{self.user.pk}", output)
                self.assertIn("events: Event reminder", output)
                self.assertIn("Stopped.", output)

    def test_unknown_user(self) -> None:
        for user in ("999999", "nobody@kbtu.kz"):
            with self.assertRaisesMessage(CommandError, "No active user"):
                call_command("listen_notifications", user=user)

    def test_redis_down(self) -> None:
        with patch(f"{COMMAND}.subscribe", side_effect=RedisConnectionError("refused")):
            with self.assertRaisesMessage(CommandError, "Redis is not available"):
                call_command("listen_notifications", user=str(self.user.pk))
