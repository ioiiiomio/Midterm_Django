"""Shared test data for the library tests."""

import io
import shutil
import tempfile

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from pypdf import PdfWriter
from rest_framework.test import APITestCase

from apps.abstracts.cache import invalidate_prefix
from apps.abstracts.testing import RedisTestMixin
from apps.library.models import Resource
from apps.tutoring.models import Subject
from apps.users.models import User


TEMP_MEDIA = tempfile.mkdtemp()
PASSWORD = "pass12345"


def remove_temp_media() -> None:
    """Delete uploaded test files; each test module calls it in tearDownModule."""
    shutil.rmtree(TEMP_MEDIA, ignore_errors=True)


def make_file(name: str = "notes.pdf") -> SimpleUploadedFile:
    return SimpleUploadedFile(name, b"some file content")


def make_pdf(name: str = "real.pdf", pages: int = 2) -> SimpleUploadedFile:
    """A real, valid PDF file with the given number of empty pages."""
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=200, height=200)
    buffer = io.BytesIO()
    writer.write(buffer)
    return SimpleUploadedFile(name, buffer.getvalue())


def make_user(email: str, role: str = User.Role.STUDENT, language: str = "en") -> User:
    return get_user_model().objects.create_user(
        email=email,
        password=PASSWORD,
        first_name="Test",
        last_name=role.title(),
        role=role,
        is_email_verified=True,
        preferred_language=language,
    )


@override_settings(MEDIA_ROOT=TEMP_MEDIA)
class LibraryAPITestCase(RedisTestMixin, APITestCase):
    """A student, two tutors, an admin, a subject and one resource of the first tutor."""

    def setUp(self) -> None:
        super().setUp()  # skips the test if Redis is off, clears rate-limit counters
        invalidate_prefix("library:")  # start every test with an empty library cache
        self.student = make_user("student_api@kbtu.kz")
        self.tutor = make_user("tutor_api@kbtu.kz", User.Role.TUTOR)
        self.other_tutor = make_user("tutor2_api@kbtu.kz", User.Role.TUTOR)
        self.admin = make_user("admin_api@kbtu.kz", User.Role.ADMIN)
        self.subject = Subject.objects.create(name="Algorithms")
        self.resource = Resource.objects.create(
            title="Graph Theory Notes",
            description="Lecture 1",
            file=make_file("graphs.pdf"),
            resource_type=Resource.ResourceType.LECTURE_NOTES,
            subject=self.subject,
            uploader=self.tutor,
        )

    def upload_payload(self, file: SimpleUploadedFile | None = None) -> dict[str, object]:
        return {
            "title": "Dynamic Programming",
            "description": "DP slides",
            "file": file or make_file("dp.pdf"),
            "resource_type": Resource.ResourceType.PRESENTATION,
            "subject": self.subject.pk,
        }


@override_settings(MEDIA_ROOT=TEMP_MEDIA)
class LibraryTestCase(TestCase):
    """Legacy and model tests: a tutor with one resource, a student, an admin, a subject."""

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
