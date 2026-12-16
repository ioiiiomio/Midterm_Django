from datetime import timedelta
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.events.models import Event, EventRegistration, EventWaitlistEntry
from apps.events.services import cancel_registration, register_student
from apps.events.tasks import promote_from_waitlist, send_event_reminders
from apps.users.models import User


class Sprint2Tests(TestCase):
    def setUp(self) -> None:
        cache.clear()
        self.user = User.objects.create_user(email="one@kbtu.kz", role="student")
        self.other = User.objects.create_user(email="two@kbtu.kz", role="student")
        self.event = Event.objects.create(
            title="Test",
            description="Test",
            date=timezone.now() + timedelta(hours=12),
            location="Hall",
            category="academic",
            capacity=1,
            organizer=self.user,
        )
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.url = "/api/v1/events/events/"

    def test_list_cache_and_invalidation(self) -> None:
        self.client.get(self.url)
        with self.assertNumQueries(0):
            response = self.client.get(self.url)
        self.assertEqual(response.data["results"][0]["available_spots"], 1)
        with self.captureOnCommitCallbacks(execute=True):
            register_student(self.event.pk, self.user.pk)
        self.assertEqual(self.client.get(self.url).data["results"][0]["available_spots"], 0)
        with patch("apps.events.tasks.promote_from_waitlist.delay"):
            with self.captureOnCommitCallbacks(execute=True):
                cancel_registration(self.event.pk, self.user.pk)
        self.assertEqual(self.client.get(self.url).data["results"][0]["available_spots"], 1)

    def test_rate_limit(self) -> None:
        url = self.url + f"{self.event.pk}/register/"
        for _ in range(5):
            self.assertIn(self.client.post(url).status_code, [201, 400])
        response = self.client.post(url)
        self.assertEqual(response.status_code, 429)
        self.assertIn("Retry-After", response)

    def test_fifo_promotion(self) -> None:
        EventWaitlistEntry.objects.create(event=self.event, student=self.other, position=1)
        promote_from_waitlist(self.event.pk)
        promote_from_waitlist(self.event.pk)
        self.assertEqual(EventRegistration.objects.active().get().student_id, self.other.pk)
        self.assertFalse(EventWaitlistEntry.objects.active().exists())

    @patch("apps.events.tasks.send_event_notification.delay")
    def test_reminders_idempotent(self, notify: object) -> None:
        register_student(self.event.pk, self.user.pk)
        # reminders are queued on commit, one task per registrant
        with self.captureOnCommitCallbacks(execute=True):
            send_event_reminders()
        with self.captureOnCommitCallbacks(execute=True):
            send_event_reminders()
        self.assertEqual(notify.call_count, 1)

    def test_cache_ttl_filters_and_event_mutations(self) -> None:
        self.client.get(self.url + "?category=academic")
        self.assertEqual(self.client.get(self.url + "?category=campus").data["count"], 0)
        keys = cache.keys("events:list:*")
        self.assertEqual(len(keys), 2)
        self.assertTrue(all(0 < cache.ttl(key) <= 60 for key in keys))
        with self.captureOnCommitCallbacks(execute=True):
            self.event.capacity = 2
            self.event.save()
        self.assertEqual(self.client.get(self.url).data["results"][0]["available_spots"], 2)
        with self.captureOnCommitCallbacks(execute=True):
            self.event.soft_delete()
        self.assertEqual(self.client.get(self.url).data["count"], 0)
