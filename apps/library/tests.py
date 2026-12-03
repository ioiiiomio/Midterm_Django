import io
import shutil
import tempfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from pypdf import PdfWriter
from rest_framework import status
from rest_framework.test import APITestCase

from apps.abstracts.cache import invalidate_prefix
from apps.abstracts.testing import RedisTestMixin
from apps.tutoring.models import Subject
from apps.users.models import Notification, User

from .cache import flush_downloads, pending_downloads, popular_key
from .models import Bookmark, Resource
from .tasks import (
    notify_subject_bookmarkers,
    process_uploaded_file,
    purge_deleted_resource_files,
    recompute_popular_resources,
)
from .validators import (
    MAX_FILE_SIZE,
    validate_file_extension,
    validate_file_size,
)


TEMP_MEDIA = tempfile.mkdtemp()
PASSWORD = "pass12345"


def tearDownModule() -> None:
    shutil.rmtree(TEMP_MEDIA, ignore_errors=True)


def make_file(name: str = "notes.pdf") -> SimpleUploadedFile:
    return SimpleUploadedFile(name, b"some file content")


@override_settings(MEDIA_ROOT=TEMP_MEDIA)
class LibraryTestCase(TestCase):
    """Base class: a tutor who uploaded one resource, a student, an admin and a subject."""

    def setUp(self) -> None:
        user_model = get_user_model()
        self.owner = user_model.objects.create_user(
            email="owner@kbtu.kz",
            password=PASSWORD,
            first_name="Owner",
            last_name="User",
            role=User.Role.TUTOR,
        )
        self.other = user_model.objects.create_user(
            email="other@kbtu.kz",
            password=PASSWORD,
            first_name="Other",
            last_name="User",
        )
        self.admin = user_model.objects.create_user(
            email="admin@kbtu.kz",
            password=PASSWORD,
            first_name="Admin",
            last_name="User",
            role=User.Role.ADMIN,
        )
        self.subject = Subject.objects.create(name="Linear Algebra")
        self.resource = Resource.objects.create(
            title="Matrix notes",
            description="Chapter 1",
            file=make_file(),
            resource_type=Resource.ResourceType.LECTURE_NOTES,
            subject=self.subject,
            uploader=self.owner,
        )

    def form_data(self, **extra: object) -> dict[str, object]:
        data: dict[str, object] = {
            "title": "New resource",
            "description": "",
            "resource_type": Resource.ResourceType.TEXTBOOK,
            "subject": self.subject.pk,
            "file": make_file(),
        }
        data.update(extra)
        return data


class ModelTests(LibraryTestCase):
    def test_subject_str(self) -> None:
        self.assertEqual(str(self.subject), "Linear Algebra")

    def test_resource_str(self) -> None:
        self.assertEqual(str(self.resource), "Matrix notes")

    def test_resource_linked_to_uploader(self) -> None:
        self.assertEqual(self.resource.uploader, self.owner)
        self.assertIn(self.resource, self.owner.resources.all())

    def test_soft_delete_sets_deleted_at(self) -> None:
        self.resource.soft_delete()
        self.resource.refresh_from_db()
        self.assertIsNotNone(self.resource.deleted_at)


class ValidatorTests(TestCase):
    def test_allowed_extension_passes(self) -> None:
        validate_file_extension(make_file("book.pdf"))

    def test_bad_extension_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            validate_file_extension(make_file("virus.exe"))

    def test_small_file_passes(self) -> None:
        validate_file_size(make_file())

    def test_big_file_rejected(self) -> None:
        big_file = SimpleUploadedFile("big.pdf", b"x" * (MAX_FILE_SIZE + 1))
        with self.assertRaises(ValidationError):
            validate_file_size(big_file)


class ListViewTests(LibraryTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.force_login(self.other)

    def test_list_requires_login(self) -> None:
        self.client.logout()
        response = self.client.get(reverse("library:list"))
        self.assertEqual(response.status_code, 302)

    def test_upload_link_only_for_uploaders(self) -> None:
        upload_url = reverse("library:resource_create")
        self.assertNotContains(self.client.get(reverse("library:list")), upload_url)
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(reverse("library:list")), upload_url)

    def test_list_page_opens(self) -> None:
        response = self.client.get(reverse("library:list"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Matrix notes")

    def test_search_by_title(self) -> None:
        url = reverse("library:list")
        found = self.client.get(url, {"q": "matrix"})
        missing = self.client.get(url, {"q": "chemistry"})
        self.assertContains(found, "Matrix notes")
        self.assertNotContains(missing, "Matrix notes")

    def test_filter_by_subject(self) -> None:
        other_subject = Subject.objects.create(name="Physics")
        url = reverse("library:list")
        response = self.client.get(url, {"subject": other_subject.pk})
        self.assertNotContains(response, "Matrix notes")

    def test_filter_by_type(self) -> None:
        url = reverse("library:list")
        response = self.client.get(url, {"type": "textbook"})
        self.assertNotContains(response, "Matrix notes")

    def test_deleted_resource_is_hidden(self) -> None:
        self.resource.soft_delete()
        response = self.client.get(reverse("library:list"))
        self.assertNotContains(response, "Matrix notes")


class CreateViewTests(LibraryTestCase):
    def test_create_requires_login(self) -> None:
        response = self.client.get(reverse("library:resource_create"))
        self.assertEqual(response.status_code, 302)

    def test_create_valid_resource(self) -> None:
        self.client.force_login(self.owner)
        response = self.client.post(reverse("library:resource_create"), self.form_data())
        self.assertEqual(response.status_code, 302)
        new = Resource.objects.get(title="New resource")
        self.assertEqual(new.uploader, self.owner)

    def test_student_cannot_upload(self) -> None:
        self.client.force_login(self.other)
        response = self.client.post(reverse("library:resource_create"), self.form_data())
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Resource.objects.filter(title="New resource").exists())

    def test_admin_can_upload(self) -> None:
        self.client.force_login(self.admin)
        response = self.client.post(reverse("library:resource_create"), self.form_data())
        self.assertEqual(response.status_code, 302)

    def test_create_rejects_bad_file_type(self) -> None:
        self.client.force_login(self.owner)
        data = self.form_data(file=make_file("virus.exe"))
        response = self.client.post(reverse("library:resource_create"), data)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Resource.objects.filter(title="New resource").exists())


class PermissionTests(LibraryTestCase):
    def test_owner_can_edit(self) -> None:
        self.client.force_login(self.owner)
        url = reverse("library:resource_update", args=[self.resource.pk])
        response = self.client.post(url, self.form_data(title="Changed"))
        self.assertEqual(response.status_code, 302)
        self.resource.refresh_from_db()
        self.assertEqual(self.resource.title, "Changed")

    def test_other_user_cannot_edit(self) -> None:
        self.client.force_login(self.other)
        url = reverse("library:resource_update", args=[self.resource.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 403)

    def test_other_user_cannot_delete(self) -> None:
        self.client.force_login(self.other)
        url = reverse("library:resource_delete", args=[self.resource.pk])
        response = self.client.post(url)
        self.assertEqual(response.status_code, 403)
        self.resource.refresh_from_db()
        self.assertIsNone(self.resource.deleted_at)

    def test_admin_can_edit_any_resource(self) -> None:
        self.client.force_login(self.admin)
        url = reverse("library:resource_update", args=[self.resource.pk])
        response = self.client.post(url, self.form_data(title="Fixed by admin"))
        self.assertEqual(response.status_code, 302)
        self.resource.refresh_from_db()
        self.assertEqual(self.resource.title, "Fixed by admin")

    def test_admin_can_delete_any_resource(self) -> None:
        self.client.force_login(self.admin)
        url = reverse("library:resource_delete", args=[self.resource.pk])
        self.client.post(url)
        self.resource.refresh_from_db()
        self.assertIsNotNone(self.resource.deleted_at)

    def test_owner_can_delete(self) -> None:
        self.client.force_login(self.owner)
        url = reverse("library:resource_delete", args=[self.resource.pk])
        response = self.client.post(url)
        self.assertEqual(response.status_code, 302)
        self.resource.refresh_from_db()
        self.assertIsNotNone(self.resource.deleted_at)


class DownloadTests(LibraryTestCase):
    def test_download_requires_login(self) -> None:
        url = reverse("library:resource_download", args=[self.resource.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 302)

    def test_logged_in_user_can_download(self) -> None:
        self.client.force_login(self.other)
        url = reverse("library:resource_download", args=[self.resource.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        content = b"".join(response.streaming_content)
        self.assertEqual(content, b"some file content")


class BookmarkTests(LibraryTestCase):
    def test_bookmark_is_unique_per_user_and_resource(self) -> None:
        Bookmark.objects.create(user=self.other, resource=self.resource)
        with self.assertRaises(IntegrityError):
            Bookmark.objects.create(user=self.other, resource=self.resource)

    def test_new_resource_has_zero_downloads(self) -> None:
        self.assertEqual(self.resource.download_count, 0)


@override_settings(MEDIA_ROOT=TEMP_MEDIA)
class LibraryAPITests(RedisTestMixin, APITestCase):
    """DRF API tests for resources, bookmarks, subjects, permissions and Redis."""

    def setUp(self) -> None:
        super().setUp()  # skips the test if Redis is off, clears rate-limit counters
        invalidate_prefix("library:")  # start every test with an empty library cache
        user_model = get_user_model()
        self.student = user_model.objects.create_user(
            email="student_api@kbtu.kz",
            password=PASSWORD,
            first_name="Ali",
            last_name="Student",
            role=User.Role.STUDENT,
            is_email_verified=True,
        )
        self.tutor = user_model.objects.create_user(
            email="tutor_api@kbtu.kz",
            password=PASSWORD,
            first_name="Dana",
            last_name="Tutor",
            role=User.Role.TUTOR,
            is_email_verified=True,
        )
        self.other_tutor = user_model.objects.create_user(
            email="tutor2_api@kbtu.kz",
            password=PASSWORD,
            first_name="Erlan",
            last_name="Tutor",
            role=User.Role.TUTOR,
            is_email_verified=True,
        )
        self.admin = user_model.objects.create_user(
            email="admin_api@kbtu.kz",
            password=PASSWORD,
            first_name="Admin",
            last_name="User",
            role=User.Role.ADMIN,
            is_email_verified=True,
        )
        self.subject = Subject.objects.create(name="Algorithms")
        self.resource = Resource.objects.create(
            title="Graph Theory Notes",
            description="Lecture 1",
            file=make_file("graphs.pdf"),
            resource_type=Resource.ResourceType.LECTURE_NOTES,
            subject=self.subject,
            uploader=self.tutor,
        )

    def test_student_cannot_upload_resource(self) -> None:
        self.client.force_authenticate(user=self.student)
        url = reverse("library_api:resource-list")
        payload = {
            "title": "Student Cheat Sheet",
            "file": make_file("notes.pdf"),
            "resource_type": Resource.ResourceType.STUDY_GUIDE,
            "subject": self.subject.pk,
        }
        response = self.client.post(url, payload, format="multipart")
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_tutor_can_upload_and_sets_uploader(self) -> None:
        self.client.force_authenticate(user=self.tutor)
        url = reverse("library_api:resource-list")
        payload = {
            "title": "Dynamic Programming",
            "description": "DP slides",
            "file": make_file("dp.pdf"),
            "resource_type": Resource.ResourceType.PRESENTATION,
            "subject": self.subject.pk,
        }
        response = self.client.post(url, payload, format="multipart")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["uploader"], self.tutor.pk)
        self.assertNotIn("file", response.data)

    def test_invalid_file_extension_rejected(self) -> None:
        self.client.force_authenticate(user=self.tutor)
        url = reverse("library_api:resource-list")
        payload = {
            "title": "Malware",
            "file": make_file("script.exe"),
            "resource_type": Resource.ResourceType.TEXTBOOK,
            "subject": self.subject.pk,
        }
        response = self.client.post(url, payload, format="multipart")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("file", response.data["errors"])

    def test_only_uploader_or_admin_can_edit_or_delete(self) -> None:
        url = reverse("library_api:resource-detail", kwargs={"pk": self.resource.pk})

        self.client.force_authenticate(user=self.other_tutor)
        res_other = self.client.patch(url, {"title": "Hacked"}, format="json")
        self.assertEqual(res_other.status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(user=self.admin)
        res_admin = self.client.patch(url, {"title": "Updated Title"}, format="json")
        self.assertEqual(res_admin.status_code, status.HTTP_200_OK)

    def test_download_streams_file_and_increments_counter(self) -> None:
        self.client.force_authenticate(user=self.student)
        url = reverse("library_api:resource-download", kwargs={"pk": self.resource.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(b"".join(response.streaming_content), b"some file content")
        # counted in Redis, not written to the database yet
        self.assertEqual(pending_downloads(self.resource.pk), 1)
        self.resource.refresh_from_db()
        self.assertEqual(self.resource.download_count, 0)

    def test_bookmark_and_unbookmark_flow(self) -> None:
        self.client.force_authenticate(user=self.student)
        bm_url = reverse("library_api:resource-bookmark", kwargs={"pk": self.resource.pk})
        unbm_url = reverse(
            "library_api:resource-unbookmark", kwargs={"pk": self.resource.pk}
        )

        res_create = self.client.post(bm_url)
        self.assertEqual(res_create.status_code, status.HTTP_201_CREATED)
        self.assertEqual(Bookmark.objects.active().count(), 1)

        res_delete = self.client.post(unbm_url)
        self.assertEqual(res_delete.status_code, status.HTTP_204_NO_CONTENT)
        self.assertEqual(Bookmark.objects.active().count(), 0)

    def test_my_uploads_and_popular_endpoints(self) -> None:
        self.client.force_authenticate(user=self.tutor)
        my_url = reverse("library_api:resource-my-uploads")
        res_my = self.client.get(my_url)
        self.assertEqual(res_my.status_code, status.HTTP_200_OK)

        pop_url = reverse("library_api:resource-popular")
        res_pop = self.client.get(pop_url, {"subject": self.subject.pk})
        self.assertEqual(res_pop.status_code, status.HTTP_200_OK)

    def test_subject_writes_admin_only(self) -> None:
        url = reverse("library_api:subject-list")
        self.client.force_authenticate(user=self.tutor)
        res_tutor = self.client.post(url, {"name": "Calculus"}, format="json")
        self.assertEqual(res_tutor.status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(user=self.admin)
        res_admin = self.client.post(url, {"name": "Calculus"}, format="json")
        self.assertEqual(res_admin.status_code, status.HTTP_201_CREATED)

    # Redis (4.4)
    def test_downloads_reach_database_only_after_flush(self) -> None:
        self.client.force_authenticate(user=self.student)
        url = reverse("library_api:resource-download", kwargs={"pk": self.resource.pk})
        for _ in range(5):
            self.client.get(url)
        self.resource.refresh_from_db()
        self.assertEqual(self.resource.download_count, 0)

        flush_downloads()

        self.resource.refresh_from_db()
        self.assertEqual(self.resource.download_count, 5)
        self.assertEqual(pending_downloads(self.resource.pk), 0)

    def test_download_rate_limit(self) -> None:
        self.client.force_authenticate(user=self.student)
        url = reverse("library_api:resource-download", kwargs={"pk": self.resource.pk})
        # freeze the clock: all 21 requests fall into the same one-minute window
        with patch("apps.abstracts.ratelimit._now", return_value=1_000_020.0):
            for _ in range(20):
                self.assertEqual(self.client.get(url).status_code, status.HTTP_200_OK)
            response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertIn("Retry-After", response)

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

    def test_popular_reads_ids_from_redis(self) -> None:
        self.client.force_authenticate(user=self.student)
        url = reverse("library_api:resource-popular")
        response = self.client.get(url)
        self.assertEqual([item["id"] for item in response.data], [self.resource.pk])
        self.assertEqual(cache.get(popular_key(None)), [self.resource.pk])


def make_pdf(name: str = "real.pdf", pages: int = 2) -> SimpleUploadedFile:
    """A real, valid PDF file with the given number of empty pages."""
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=200, height=200)
    buffer = io.BytesIO()
    writer.write(buffer)
    return SimpleUploadedFile(name, buffer.getvalue())


@override_settings(MEDIA_ROOT=TEMP_MEDIA)
class LibraryTaskTests(RedisTestMixin, TestCase):
    """Celery tasks (4.5). Tasks are called directly; .delay() calls are mocked."""

    def setUp(self) -> None:
        super().setUp()
        invalidate_prefix("library:")
        user_model = get_user_model()
        self.tutor = user_model.objects.create_user(
            email="tutor_task@kbtu.kz",
            password=PASSWORD,
            first_name="Dana",
            last_name="Tutor",
            role=User.Role.TUTOR,
        )
        self.student = user_model.objects.create_user(
            email="student_task@kbtu.kz",
            password=PASSWORD,
            first_name="Ali",
            last_name="Student",
            role=User.Role.STUDENT,
        )
        self.subject = Subject.objects.create(name="Physics")

    def make_resource(self, file: SimpleUploadedFile) -> Resource:
        return Resource.objects.create(
            title="Mechanics",
            file=file,
            resource_type=Resource.ResourceType.LECTURE_NOTES,
            subject=self.subject,
            uploader=self.tutor,
        )

    @patch("apps.library.tasks.send_library_email.delay")
    def test_fake_pdf_is_rejected(self, send_email: MagicMock) -> None:
        # an .exe renamed to .pdf: starts with "MZ", not with "%PDF-"
        resource = self.make_resource(SimpleUploadedFile("virus.pdf", b"MZ\x90\x00fake"))

        process_uploaded_file(resource.pk)

        resource.refresh_from_db()
        self.assertIsNotNone(resource.deleted_at)
        self.assertTrue(Notification.objects.filter(user=self.tutor).exists())
        send_email.assert_called_once()

    @patch("apps.library.tasks.notify_subject_bookmarkers.delay")
    def test_real_pdf_gets_size_and_pages(self, notify_bookmarkers: MagicMock) -> None:
        resource = self.make_resource(make_pdf(pages=3))

        process_uploaded_file(resource.pk)

        resource.refresh_from_db()
        self.assertIsNone(resource.deleted_at)
        self.assertEqual(resource.page_count, 3)
        self.assertGreater(resource.file_size, 0)
        notify_bookmarkers.assert_called_once_with(resource.pk)

    @patch("apps.library.tasks.notify_subject_bookmarkers.delay")
    def test_processing_twice_runs_once(self, notify_bookmarkers: MagicMock) -> None:
        resource = self.make_resource(make_pdf())
        process_uploaded_file(resource.pk)
        process_uploaded_file(resource.pk)
        notify_bookmarkers.assert_called_once()

    @patch("apps.library.tasks.send_library_email.delay")
    def test_bookmarkers_of_the_subject_are_notified(self, send_email: MagicMock) -> None:
        old = self.make_resource(make_pdf("old.pdf"))
        Bookmark.objects.create(user=self.student, resource=old)
        Bookmark.objects.create(user=self.tutor, resource=old)  # the uploader himself
        new = self.make_resource(make_pdf("new.pdf"))

        notify_subject_bookmarkers(new.pk)

        self.assertTrue(Notification.objects.filter(user=self.student).exists())
        self.assertFalse(Notification.objects.filter(user=self.tutor).exists())
        send_email.assert_called_once()

    def test_purge_removes_only_old_deleted_files(self) -> None:
        old = self.make_resource(make_pdf("old.pdf"))
        recent = self.make_resource(make_pdf("recent.pdf"))
        Resource.objects.filter(pk=old.pk).update(
            deleted_at=timezone.now() - timedelta(days=31)
        )
        Resource.objects.filter(pk=recent.pk).update(
            deleted_at=timezone.now() - timedelta(days=10)
        )
        old_path = old.file.path

        purged = purge_deleted_resource_files()

        self.assertEqual(purged, 1)
        old.refresh_from_db()
        recent.refresh_from_db()
        self.assertEqual(old.file.name, "")
        self.assertFalse(Path(old_path).exists())
        self.assertTrue(Path(recent.file.path).exists())

    def test_recompute_saves_downloads_and_rebuilds_popular(self) -> None:
        resource = self.make_resource(make_pdf())
        cache.set(f"library:downloads:{resource.pk}", 7, timeout=None)

        recompute_popular_resources()

        resource.refresh_from_db()
        self.assertEqual(resource.download_count, 7)
        self.assertEqual(cache.get(popular_key(None)), [resource.pk])
        self.assertEqual(cache.get(popular_key(self.subject.pk)), [resource.pk])
