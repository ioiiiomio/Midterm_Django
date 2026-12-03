"""Celery tasks: file check, bookmark notifications, purge, popular (4.5)."""

from datetime import timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework import status

from apps.abstracts.cache import invalidate_prefix
from apps.abstracts.testing import RedisTestMixin
from apps.library.cache import popular_key
from apps.library.models import Bookmark, Resource
from apps.library.tasks import (
    looks_like,
    notify_subject_bookmarkers,
    process_uploaded_file,
    purge_deleted_resource_files,
    recompute_popular_resources,
)
from apps.tutoring.models import Subject
from apps.users.models import Notification, User

from .helpers import (
    TEMP_MEDIA,
    LibraryAPITestCase,
    make_pdf,
    make_user,
    remove_temp_media,
)


def tearDownModule() -> None:
    remove_temp_media()


class FileSignatureTests(TestCase):
    """looks_like() compares the first bytes with what the extension promises."""

    def test_real_files_pass(self) -> None:
        self.assertTrue(looks_like(".pdf", b"%PDF-1.7 ..."))
        self.assertTrue(looks_like(".docx", b"PK\x03\x04..."))
        self.assertTrue(looks_like(".ppt", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1..."))
        self.assertTrue(looks_like(".txt", "Конспект лекции".encode()))

    def test_fake_files_fail(self) -> None:
        self.assertFalse(looks_like(".pdf", b"MZ\x90\x00"))  # a Windows .exe
        self.assertFalse(looks_like(".docx", b"%PDF-1.7"))
        self.assertFalse(looks_like(".txt", b"text\x00with zero byte"))


@override_settings(MEDIA_ROOT=TEMP_MEDIA)
class LibraryTaskTests(RedisTestMixin, TestCase):
    """Tasks are called directly; .delay() calls are mocked."""

    def setUp(self) -> None:
        super().setUp()
        invalidate_prefix("library:")
        self.tutor = make_user("tutor_task@kbtu.kz", User.Role.TUTOR)
        self.student = make_user("student_task@kbtu.kz")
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
        self.assertEqual(purge_deleted_resource_files(), 0)  # second run has nothing to do

    def test_recompute_saves_downloads_and_rebuilds_popular(self) -> None:
        resource = self.make_resource(make_pdf())
        cache.set(f"library:downloads:{resource.pk}", 7, timeout=None)

        recompute_popular_resources()

        resource.refresh_from_db()
        self.assertEqual(resource.download_count, 7)
        self.assertEqual(cache.get(popular_key(None)), [resource.pk])
        self.assertEqual(cache.get(popular_key(self.subject.pk)), [resource.pk])


class TaskStartTests(LibraryAPITestCase):
    """The API starts the file check only after the database save is committed."""

    @patch("apps.library.viewsets.process_uploaded_file.delay")
    def test_upload_starts_file_check(self, process: MagicMock) -> None:
        self.client.force_authenticate(user=self.tutor)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                reverse("library_api:resource-list"), self.upload_payload(), format="multipart"
            )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        process.assert_called_once_with(response.data["id"])

    @patch("apps.library.viewsets.process_uploaded_file.delay")
    def test_new_file_is_checked_again(self, process: MagicMock) -> None:
        Resource.objects.filter(pk=self.resource.pk).update(file_size=100)
        self.client.force_authenticate(user=self.tutor)
        url = reverse("library_api:resource-detail", kwargs={"pk": self.resource.pk})
        with self.captureOnCommitCallbacks(execute=True):
            self.client.patch(url, {"file": make_pdf("new.pdf")}, format="multipart")
        process.assert_called_once_with(self.resource.pk)
        self.resource.refresh_from_db()
        self.assertIsNone(self.resource.file_size)  # reset, waits for the new check

    @patch("apps.library.viewsets.process_uploaded_file.delay")
    def test_title_change_does_not_recheck(self, process: MagicMock) -> None:
        self.client.force_authenticate(user=self.tutor)
        url = reverse("library_api:resource-detail", kwargs={"pk": self.resource.pk})
        with self.captureOnCommitCallbacks(execute=True):
            self.client.patch(url, {"title": "New title"})
        process.assert_not_called()
