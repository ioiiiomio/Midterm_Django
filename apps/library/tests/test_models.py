"""Models and validators."""

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.test import TestCase

from apps.library.models import Bookmark, Resource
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


class ResourceConstraintTests(LibraryTestCase):
    """Database CHECK constraints from E1-04: bad rows are refused even outside the API."""

    def make_resource(self, **fields: object) -> None:
        values: dict[str, object] = {
            "title": "Vectors",
            "file": make_file("vectors.pdf"),
            "resource_type": Resource.ResourceType.TEXTBOOK,
            "subject": self.subject,
            "uploader": self.owner,
        }
        values.update(fields)
        Resource.objects.create(**values)

    def test_blank_title_is_refused(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make_resource(title="")

    def test_unknown_resource_type_is_refused(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make_resource(resource_type="video")

    def test_zero_file_size_is_refused(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            Resource.objects.filter(pk=self.resource.pk).update(file_size=0)

    def test_unchecked_file_size_may_be_empty(self) -> None:
        Resource.objects.filter(pk=self.resource.pk).update(file_size=None)
        self.resource.refresh_from_db()
        self.assertIsNone(self.resource.file_size)

    def test_every_field_has_help_text(self) -> None:
        for model in (Resource, Bookmark):
            for field in model._meta.get_fields():
                if field.concrete and field.name not in {
                    "id", "created_at", "updated_at", "deleted_at",
                }:
                    self.assertTrue(field.help_text, f"{model.__name__}.{field.name}")
