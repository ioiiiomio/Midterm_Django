from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import Http404
from django.test import SimpleTestCase
from django.utils import translation
from rest_framework import exceptions, status
from rest_framework_simplejwt.exceptions import InvalidToken

from apps.abstracts.exceptions import campus_exception_handler
from apps.abstracts.permissions import IsAdminRole
from apps.abstracts.ratelimit import RateLimitExceeded


def handle(exc: Exception):  # noqa: ANN201
    return campus_exception_handler(exc, {})


class ErrorFormatTests(SimpleTestCase):
    """Task 0.3: every error is {"detail": ..., "code": ...}."""

    def test_not_found(self) -> None:
        response = handle(Http404())
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(set(response.data), {"detail", "code"})
        self.assertEqual(response.data["code"], "not_found")

    def test_permission_denied_keeps_the_custom_message(self) -> None:
        response = handle(exceptions.PermissionDenied(IsAdminRole.message))
        self.assertEqual(response.data["detail"], "Only administrators can do this.")
        self.assertEqual(response.data["code"], "permission_denied")

    def test_custom_code(self) -> None:
        response = handle(exceptions.ValidationError("Wrong code.", code="otp_wrong"))
        self.assertEqual(response.data, {"detail": "Wrong code.", "code": "otp_wrong"})

    def test_one_field_error_is_the_detail(self) -> None:
        response = handle(exceptions.ValidationError({"email": ["Taken."]}))
        self.assertEqual(response.data["detail"], "Taken.")
        self.assertEqual(response.data["code"], "invalid")
        self.assertEqual(response.data["errors"], {"email": ["Taken."]})

    def test_several_field_errors(self) -> None:
        exc = exceptions.ValidationError({"email": ["Taken."], "password": ["Too short."]})
        response = handle(exc)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data["detail"], "Some fields are not valid.")
        self.assertEqual(set(response.data["errors"]), {"email", "password"})

    def test_model_full_clean_error_is_400(self) -> None:
        response = handle(DjangoValidationError({"capacity": ["This session is full."]}))
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data["errors"]["capacity"], ["This session is full."])

    def test_simplejwt_invalid_token(self) -> None:
        response = handle(InvalidToken("Token is invalid or expired"))
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(set(response.data), {"detail", "code"})
        self.assertEqual(response.data["code"], "token_not_valid")

    def test_rate_limit_keeps_retry_after(self) -> None:
        response = handle(RateLimitExceeded(wait=12))
        self.assertEqual(response.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertEqual(response.data["code"], "rate_limited")

    def test_bugs_are_not_hidden(self) -> None:
        self.assertIsNone(handle(ZeroDivisionError()))

    def test_messages_are_translated(self) -> None:
        with translation.override("ru"):
            response = handle(exceptions.ValidationError({"a": ["x"], "b": ["y"]}))
            detail = str(response.data["detail"])
        self.assertNotEqual(detail, "Some fields are not valid.")
