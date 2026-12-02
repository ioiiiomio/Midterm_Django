import shutil
import tempfile

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from apps.abstracts.cache import invalidate_prefix
from apps.abstracts.testing import RedisTestMixin
from apps.tutoring.models import Subject
from apps.users.models import User

from .cache import flush_downloads, pending_downloads, popular_key
from .models import Bookmark, Resource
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
    """DRF API tests for resources, bookmarks, subjects, permissions, and Redis."""

    def setUp(self) -> None:
        super().setUp()
        invalidate_prefix("library:")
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
        self.assertIn("file", response.data)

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
