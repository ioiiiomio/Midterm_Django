"""Translations: library messages come back in Russian and Kazakh (4.6)."""

from unittest.mock import MagicMock, patch

from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import translation
from rest_framework import status
from rest_framework_simplejwt.tokens import AccessToken

from apps.library.models import Resource
from apps.library.tasks import process_uploaded_file
from apps.library.validators import MAX_FILE_SIZE, validate_file_size
from apps.users.cache import language_key
from apps.users.models import Notification, User

from .helpers import LibraryAPITestCase, make_file, make_user, remove_temp_media


def tearDownModule() -> None:
    remove_temp_media()


class UploadErrorLanguageTests(LibraryAPITestCase):
    """Upload errors come back in the language the middleware picks for the request."""

    def upload_exe(self, url_suffix: str = "", **headers: str) -> str:
        url = reverse("library_api:resource-list") + url_suffix
        payload = self.upload_payload(make_file("script.exe"))
        response = self.client.post(url, payload, format="multipart", **headers)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        return str(response.data["errors"]["file"][0])

    def test_english_by_default(self) -> None:
        self.client.force_authenticate(user=self.tutor)
        self.assertIn("Unsupported file type", self.upload_exe())

    def test_russian_from_lang_parameter(self) -> None:
        self.client.force_authenticate(user=self.tutor)
        self.assertIn("Неподдерживаемый тип файла", self.upload_exe("?lang=ru"))

    def test_kazakh_from_accept_language_header(self) -> None:
        self.client.force_authenticate(user=self.tutor)
        message = self.upload_exe(HTTP_ACCEPT_LANGUAGE="kk")
        self.assertIn("Қолдау көрсетілмейтін файл түрі", message)

    def test_users_preferred_language(self) -> None:
        tutor = make_user("ru_tutor@kbtu.kz", User.Role.TUTOR, language="ru")
        cache.delete(language_key(tutor.pk))  # no language left in Redis from another test
        # a real JWT, so the middleware can find the user and read preferred_language
        token = AccessToken.for_user(tutor)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        self.assertIn("Неподдерживаемый тип файла", self.upload_exe())

    def test_permission_error_in_russian(self) -> None:
        self.client.force_authenticate(user=self.student)
        url = reverse("library_api:resource-list") + "?lang=ru"
        response = self.client.post(url, self.upload_payload(), format="multipart")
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
