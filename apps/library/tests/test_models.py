"""Models and validators."""

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError
from django.test import TestCase

from apps.library.models import Bookmark
from apps.library.validators import (
    MAX_FILE_SIZE,
    validate_file_extension,
    validate_file_size,
)

from .helpers import LibraryTestCase, make_file, remove_temp_media


def tearDownModule() -> None:
    remove_temp_media()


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


class BookmarkTests(LibraryTestCase):
    def test_bookmark_is_unique_per_user_and_resource(self) -> None:
        Bookmark.objects.create(user=self.other, resource=self.resource)
        with self.assertRaises(IntegrityError):
            Bookmark.objects.create(user=self.other, resource=self.resource)

    def test_new_resource_has_zero_downloads(self) -> None:
        self.assertEqual(self.resource.download_count, 0)
