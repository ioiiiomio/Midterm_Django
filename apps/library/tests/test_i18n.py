"""Translations: library messages come back in Russian and Kazakh (4.6)."""

from unittest.mock import MagicMock, patch

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import translation
from rest_framework import status

from apps.library.models import Resource
from apps.library.tasks import process_uploaded_file
from apps.library.validators import MAX_FILE_SIZE, validate_file_size
from apps.users.models import Notification

from .helpers import LibraryAPITestCase, make_file, remove_temp_media


def tearDownModule() -> None:
    remove_temp_media()


class UploadErrorLanguageTests(LibraryAPITestCase):
    """Upload errors come back in the active language."""

    def upload_exe(self) -> str:
        self.client.force_authenticate(user=self.tutor)
        url = reverse("library_api:resource-list")
        payload = self.upload_payload(make_file("script.exe"))
        response = self.client.post(url, payload, format="multipart")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        return str(response.data["file"][0])

    def test_english(self) -> None:
        with translation.override("en"):
            self.assertIn("Unsupported file type", self.upload_exe())

    def test_russian(self) -> None:
        with translation.override("ru"):
            self.assertIn("Неподдерживаемый тип файла", self.upload_exe())

    def test_kazakh(self) -> None:
        with translation.override("kk"):
            self.assertIn("Қолдау көрсетілмейтін файл түрі", self.upload_exe())

    def test_permission_error_in_russian(self) -> None:
        self.client.force_authenticate(user=self.student)
        with translation.override("ru"):
            response = self.client.post(
                reverse("library_api:resource-list"), self.upload_payload(), format="multipart"
            )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn("Загружать материалы могут только", str(response.data["detail"]))


class LabelLanguageTests(LibraryAPITestCase):
    def test_resource_type_labels(self) -> None:
        with translation.override("ru"):
            self.assertEqual(str(Resource.ResourceType.TEXTBOOK.label), "Учебник")
        with translation.override("kk"):
            self.assertEqual(str(Resource.ResourceType.TEXTBOOK.label), "Оқулық")

    def test_too_large_message(self) -> None:
        big_file = SimpleUploadedFile("big.pdf", b"x" * (MAX_FILE_SIZE + 1))
        with translation.override("kk"):
            with self.assertRaises(ValidationError) as error:
                validate_file_size(big_file)
            self.assertIn("Файл тым үлкен", error.exception.messages[0])


class NotificationLanguageTests(LibraryAPITestCase):
    """Task messages use the receiver's preferred_language, not the server's."""

    @patch("apps.library.tasks.send_library_email.delay")
    def test_rejection_in_uploaders_language(self, send_email: MagicMock) -> None:
        self.tutor.preferred_language = "ru"
        self.tutor.save(update_fields=["preferred_language"])
        Resource.objects.filter(pk=self.resource.pk).update(file_size=None)

        process_uploaded_file(self.resource.pk)  # "some file content" is not a real PDF

        notification = Notification.objects.get(user=self.tutor)
        self.assertEqual(notification.title, "Ваш файл отклонён")
        send_email.assert_called_once()
