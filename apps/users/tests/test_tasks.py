from datetime import timedelta

from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from apps.abstracts.tasks import PING_KEY, ping
from apps.abstracts.testing import RedisTestMixin
from apps.users.models import Notification, User
from apps.users.tasks import purge_old_read_notifications, purge_unverified_users
from apps.users.tests.helpers import PASSWORD, make_user
from settings.base import CELERY_BEAT_SCHEDULE


def age(obj: User | Notification, **delta: int) -> None:
    """created_at is auto_now_add, so move it back with an UPDATE."""
    type(obj).objects.filter(pk=obj.pk).update(created_at=timezone.now() - timedelta(**delta))


class PurgeUnverifiedUsersTests(TestCase):
    def test_deletes_only_old_unverified_accounts(self) -> None:
        old = make_user(email="old@kbtu.kz", is_email_verified=False)
        new = make_user(email="new@kbtu.kz", is_email_verified=False)
        verified = make_user(email="ok@kbtu.kz")
        staff = make_user(email="staff@kbtu.kz", is_email_verified=False, is_staff=True)
        logged_in = make_user(
            email="page@kbtu.kz", is_email_verified=False, last_login=timezone.now()
        )
        for user in (old, verified, staff, logged_in):
            age(user, hours=73)
        age(new, hours=71)

        self.assertEqual(purge_unverified_users(), 1)

        self.assertFalse(User.objects.filter(pk=old.pk).exists())  # really deleted
        self.assertEqual(
            set(User.objects.values_list("email", flat=True)),
            {"new@kbtu.kz", "ok@kbtu.kz", "staff@kbtu.kz", "page@kbtu.kz"},
        )

    def test_safe_to_run_twice(self) -> None:
        age(make_user(is_email_verified=False), days=4)
        self.assertEqual(purge_unverified_users(), 1)
        self.assertEqual(purge_unverified_users(), 0)

    def test_scheduled_daily(self) -> None:
        entry = CELERY_BEAT_SCHEDULE["users-purge-unverified"]
        self.assertEqual(entry["task"], "apps.users.tasks.purge_unverified_users")
        self.assertEqual(entry["schedule"].hour, {3})


class PurgedEmailCanRegisterAgainTests(RedisTestMixin, APITestCase):
    def test_typo_email_is_free_again(self) -> None:
        age(make_user(email="typo@kbtu.kz", is_email_verified=False), days=4)
        purge_unverified_users()

        response = self.client.post(
            reverse("users_api:auth-register"),
            {
                "email": "typo@kbtu.kz",
                "first_name": "Aru",
                "last_name": "S",
                "password": PASSWORD,
                "password_confirm": PASSWORD,
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)


class PurgeReadNotificationsTests(TestCase):
    def test_deletes_only_read_older_than_90_days(self) -> None:
        user = make_user()
        long_ago = timezone.now() - timedelta(days=91)
        old_read = Notification.objects.create(user=user, title="old", read_at=long_ago)
        Notification.objects.create(user=user, title="recent", read_at=timezone.now())
        old_unread = Notification.objects.create(user=user, title="unread")
        age(old_unread, days=200)

        self.assertEqual(purge_old_read_notifications(), 1)

        self.assertFalse(Notification.objects.filter(pk=old_read.pk).exists())
        self.assertEqual(Notification.objects.count(), 2)


class PingTests(RedisTestMixin, TestCase):
    def test_ping_writes_a_heartbeat(self) -> None:
        cache.delete(PING_KEY)
        stamp = ping()
        self.assertEqual(cache.get(PING_KEY), stamp)
        self.assertIn("abstracts-ping", CELERY_BEAT_SCHEDULE)
        self.assertEqual(ping.name, "abstracts.ping")
