"""Task 5.6: every tutoring message is translated, and the API returns it in the user's language."""

import ast
import gettext
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path

from django.apps import apps
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from django.utils import timezone, translation
from django.utils.translation import gettext as translate
from rest_framework.response import Response
from rest_framework.test import APITestCase

from apps.abstracts.testing import ClearRateLimitsMixin, clear_rate_limits
from apps.tutoring.models import Booking, Review, Subject, TutoringSession, TutorProfile
from apps.users.models import User


LANGUAGES = ("en", "ru", "kk")
GETTEXT_NAMES = {"_", "gettext", "gettext_lazy", "ngettext", "ngettext_lazy"}
SKIPPED_DIRECTORIES = {"tests", "migrations"}


def locale_catalog(language: str) -> dict[str, str]:
    app_path = Path(apps.get_app_config("tutoring").path)
    mo_file = app_path / "locale" / language / "LC_MESSAGES" / "django.mo"
    with mo_file.open("rb") as handle:
        return dict(gettext.GNUTranslations(handle)._catalog)


def messages_in_code() -> dict[str, str]:
    """Every literal message wrapped in gettext in the app code: {message: "file:line"}."""
    app_path = Path(apps.get_app_config("tutoring").path)
    found: dict[str, str] = {}
    for path in sorted(app_path.rglob("*.py")):
        if SKIPPED_DIRECTORIES & set(path.relative_to(app_path).parts):
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if not (isinstance(node, ast.Call) and node.args):
                continue
            function = node.func
            name = function.id if isinstance(function, ast.Name) else getattr(function, "attr", "")
            first = node.args[0]
            if name in GETTEXT_NAMES and isinstance(first, ast.Constant) and first.value:
                found.setdefault(first.value, f"{path.name}:{node.lineno}")
    return found


class CatalogTests(SimpleTestCase):
    """A message added in code but forgotten in the .po / not compiled into the .mo fails here."""

    def test_the_scan_finds_the_messages(self) -> None:
        messages = messages_in_code()
        self.assertGreaterEqual(len(messages), 20)
        self.assertIn("This tutoring session is full.", messages)

    def test_every_message_is_in_all_three_compiled_catalogs(self) -> None:
        messages = messages_in_code()
        for language in LANGUAGES:
            catalog = locale_catalog(language)
            for message, where in messages.items():
                with self.subTest(language=language, message=message):
                    self.assertTrue(
                        message in catalog, f"{where}: not in the compiled {language} catalog"
                    )

    def test_russian_and_kazakh_are_really_translated(self) -> None:
        for language in ("ru", "kk"):
            catalog = locale_catalog(language)
            for message, where in messages_in_code().items():
                with self.subTest(language=language, message=message):
                    translated = catalog.get(message, "")
                    self.assertTrue(translated.strip(), f"{where}: empty {language} translation")
                    self.assertNotEqual(translated, message, f"{where}: {language} is English")


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class ApiErrorTranslationTests(ClearRateLimitsMixin, APITestCase):
    """Booking, session, review and permission errors come back in the active language."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.student = cls.user("student")
        cls.other_student = cls.user("other-student")
        cls.tutor_user = cls.user("tutor", User.Role.TUTOR)
        cls.subject = Subject.objects.create(name="Math")
        cls.tutor = TutorProfile.objects.create(
            user=cls.tutor_user, headline="Mentor", hourly_rate=25
        )
        cls.tutor.subjects.add(cls.subject)
        cls.session = cls.session_for(days=2)
        cls.past_session = cls.session_for(days=-2)

    @staticmethod
    def user(name: str, role: str = User.Role.STUDENT) -> User:
        return User.objects.create_user(
            email=f"{name}@example.com",
            password="CampusHub2026!",
            first_name=name,
            last_name="Test",
            role=role,
            is_email_verified=True,
        )

    @classmethod
    def session_for(cls, days: int, hours: int = 0) -> TutoringSession:
        start = timezone.now() + timedelta(days=days, hours=hours)
        return TutoringSession.objects.create(
            tutor=cls.tutor,
            subject=cls.subject,
            title="Algebra",
            starts_at=start,
            ends_at=start + timedelta(hours=1),
            capacity=1,
        )

    @staticmethod
    def url(name: str, pk: int | None = None) -> str:
        return reverse(f"tutoring_api:{name}", kwargs={"pk": pk} if pk else None)

    def assert_in_every_language(
        self, user: User, status: int, message: str, call: Callable[[], Response]
    ) -> None:
        """Run call() once per language; the response must hold the message in that language."""
        self.client.force_authenticate(user=user)
        for language in LANGUAGES:
            with self.subTest(language=language, message=message):
                clear_rate_limits()
                with translation.override(language):
                    expected = translate(message)
                    response = call()
                self.assertEqual(response.status_code, status, response.data)
                self.assertIn(expected, str(response.data))
                if language != "en":
                    self.assertNotEqual(expected, message)
                    self.assertNotIn(message, str(response.data))

    def test_full_session(self) -> None:
        Booking.objects.create(student=self.other_student, session=self.session)
        self.assert_in_every_language(
            self.student,
            400,
            "This tutoring session is full.",
            lambda: self.client.post(self.url("session-book", self.session.pk)),
        )

    def test_duplicate_booking(self) -> None:
        Booking.objects.create(student=self.student, session=self.session)
        self.assert_in_every_language(
            self.student,
            400,
            "You already have a booking for this session.",
            lambda: self.client.post(self.url("session-book", self.session.pk)),
        )

    def test_overlapping_booking(self) -> None:
        Booking.objects.create(student=self.student, session=self.session)
        overlapping = TutoringSession.objects.create(
            tutor=self.tutor,
            subject=self.subject,
            title="Overlap",
            starts_at=self.session.starts_at + timedelta(minutes=30),
            ends_at=self.session.ends_at + timedelta(minutes=30),
            capacity=1,
        )
        self.assert_in_every_language(
            self.student,
            400,
            "You already have a booking that overlaps this time.",
            lambda: self.client.post(self.url("session-book", overlapping.pk)),
        )

    def test_a_tutor_cannot_book(self) -> None:
        self.assert_in_every_language(
            self.tutor_user,
            403,
            "Only the student who owns this booking can access it.",
            lambda: self.client.post(self.url("session-book", self.session.pk)),
        )

    def test_cancelling_after_the_start(self) -> None:
        booking = Booking.objects.create(student=self.student, session=self.past_session)
        self.assert_in_every_language(
            self.student,
            400,
            "A booking cannot be cancelled after the session starts.",
            lambda: self.client.post(self.url("booking-cancel", booking.pk)),
        )

    def test_session_cannot_start_in_the_past(self) -> None:
        start = timezone.now() - timedelta(days=1)
        payload = {
            "subject": self.subject.pk,
            "title": "Late",
            "starts_at": start.isoformat(),
            "ends_at": (start + timedelta(hours=1)).isoformat(),
            "capacity": 1,
        }
        self.assert_in_every_language(
            self.tutor_user,
            400,
            "A tutoring session must start in the future.",
            lambda: self.client.post(self.url("session-list"), payload),
        )

    def test_session_must_end_after_it_starts(self) -> None:
        start = timezone.now() + timedelta(days=5)
        payload = {
            "subject": self.subject.pk,
            "title": "Backwards",
            "starts_at": start.isoformat(),
            "ends_at": (start - timedelta(hours=1)).isoformat(),
            "capacity": 1,
        }
        self.assert_in_every_language(
            self.tutor_user,
            400,
            "The end time must be after the start time.",
            lambda: self.client.post(self.url("session-list"), payload),
        )

    def test_a_started_session_cannot_be_cancelled(self) -> None:
        self.assert_in_every_language(
            self.tutor_user,
            400,
            "Sessions that have already started cannot be cancelled.",
            lambda: self.client.post(self.url("session-cancel", self.past_session.pk)),
        )

    def test_review_before_the_session_ends(self) -> None:
        booking = Booking.objects.create(student=self.student, session=self.session)
        self.assert_in_every_language(
            self.student,
            400,
            "A review can be submitted after the session ends.",
            lambda: self.client.post(
                self.url("review-list"), {"booking": booking.pk, "rating": 5}
            ),
        )

    def test_review_edit_window(self) -> None:
        booking = Booking.objects.create(student=self.student, session=self.past_session)
        review = Review.objects.create(booking=booking, rating=4)
        Review.objects.filter(pk=review.pk).update(created_at=timezone.now() - timedelta(days=8))
        self.assert_in_every_language(
            self.student,
            403,
            "Only the author can change a review; editing is allowed for 7 days.",
            lambda: self.client.patch(self.url("review-detail", review.pk), {"rating": 1}),
        )

    def test_another_tutor_cannot_change_a_session(self) -> None:
        other = self.user("other-tutor", User.Role.TUTOR)
        self.assert_in_every_language(
            other,
            403,
            "Only the tutor who owns this profile or session can manage it.",
            lambda: self.client.patch(self.url("session-detail", self.session.pk), {"title": "X"}),
        )
