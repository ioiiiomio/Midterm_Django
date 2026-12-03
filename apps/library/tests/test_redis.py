"""Redis: download counter, rate limits, subject and popular cache (4.4)."""

from unittest.mock import patch

from django.core.cache import cache
from django.urls import reverse
from rest_framework import status

from apps.library.cache import flush_downloads, pending_downloads, popular_key
from apps.tutoring.models import Subject
from apps.users.models import User

from .helpers import LibraryAPITestCase, make_file, make_user, remove_temp_media


def tearDownModule() -> None:
    remove_temp_media()


class DownloadCounterTests(LibraryAPITestCase):
    def download_url(self) -> str:
        return reverse("library_api:resource-download", kwargs={"pk": self.resource.pk})

    def test_download_is_counted_in_redis_not_in_db(self) -> None:
        self.client.force_authenticate(user=self.student)
        self.client.get(self.download_url())
        self.assertEqual(pending_downloads(self.resource.pk), 1)
        self.resource.refresh_from_db()
        self.assertEqual(self.resource.download_count, 0)

    def test_downloads_reach_database_only_after_flush(self) -> None:
        self.client.force_authenticate(user=self.student)
        for _ in range(5):
            self.client.get(self.download_url())
        self.resource.refresh_from_db()
        self.assertEqual(self.resource.download_count, 0)

        flush_downloads()

        self.resource.refresh_from_db()
        self.assertEqual(self.resource.download_count, 5)
        self.assertEqual(pending_downloads(self.resource.pk), 0)


class RateLimitTests(LibraryAPITestCase):
    # freeze the clock: all requests fall into the same one-minute window
    @patch("apps.abstracts.ratelimit._now", return_value=1_000_020.0)
    def test_download_rate_limit(self, _now: object) -> None:
        self.client.force_authenticate(user=self.student)
        url = reverse("library_api:resource-download", kwargs={"pk": self.resource.pk})
        for _ in range(20):
            self.assertEqual(self.client.get(url).status_code, status.HTTP_200_OK)
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertIn("Retry-After", response)

    @patch("apps.abstracts.ratelimit._now", return_value=1_000_020.0)
    def test_upload_rate_limit(self, _now: object) -> None:
        self.client.force_authenticate(user=self.tutor)
        url = reverse("library_api:resource-list")
        for number in range(10):
            payload = self.upload_payload(make_file(f"file{number}.pdf"))
            response = self.client.post(url, payload, format="multipart")
            self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        response = self.client.post(url, self.upload_payload(), format="multipart")
        self.assertEqual(response.status_code, status.HTTP_429_TOO_MANY_REQUESTS)

    @patch("apps.abstracts.ratelimit._now", return_value=1_000_020.0)
    def test_limit_is_per_user(self, _now: object) -> None:
        url = reverse("library_api:resource-download", kwargs={"pk": self.resource.pk})
        self.client.force_authenticate(user=self.student)
        for _ in range(21):
            self.client.get(url)
        self.client.force_authenticate(user=make_user("second@kbtu.kz", User.Role.STUDENT))
        self.assertEqual(self.client.get(url).status_code, status.HTTP_200_OK)


class SubjectCacheTests(LibraryAPITestCase):
    def test_subject_list_is_cached_and_cleared_on_change(self) -> None:
        self.client.force_authenticate(user=self.student)
        url = reverse("library_api:subject-list")
        self.client.get(url)  # fills the cache
        with self.assertNumQueries(0):
            response = self.client.get(url)
        self.assertEqual(response.data["count"], 1)

        with self.captureOnCommitCallbacks(execute=True):
            Subject.objects.create(name="Databases")
        response = self.client.get(url)
        self.assertEqual(response.data["count"], 2)


class PopularTests(LibraryAPITestCase):
    def test_popular_reads_ids_from_redis(self) -> None:
        self.client.force_authenticate(user=self.student)
        response = self.client.get(reverse("library_api:resource-popular"))
        self.assertEqual([item["id"] for item in response.data], [self.resource.pk])
        self.assertEqual(cache.get(popular_key(None)), [self.resource.pk])

    def test_popular_skips_resources_deleted_after_caching(self) -> None:
        self.client.force_authenticate(user=self.student)
        url = reverse("library_api:resource-popular")
        self.client.get(url)  # caches the id
        self.resource.soft_delete()
        self.assertEqual(self.client.get(url).data, [])

    def test_popular_by_subject(self) -> None:
        self.client.force_authenticate(user=self.student)
        other = Subject.objects.create(name="Physics")
        response = self.client.get(reverse("library_api:resource-popular"), {"subject": other.pk})
        self.assertEqual(response.data, [])
