import shutil
import tempfile
from io import StringIO

from django.apps import apps
from django.core.management import call_command
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.clubs.models import Club, ClubAnnouncement, Membership
from apps.events.models import Event, EventRegistration, EventWaitlistEntry
from apps.events.services import cancel_registration
from apps.events.tasks import promote_from_waitlist
from apps.library.models import Bookmark, Resource
from apps.tutoring.models import Booking, TutoringSession
from apps.users.models import Notification, StudentProfile, User


PROJECT_APPS = ("users", "events", "clubs", "library", "tutoring")


class SeedDemoTests(TestCase):
    """Task 6.1: one command fills every app, and running it again changes nothing."""

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls.media_root = tempfile.mkdtemp()
        cls.media_override = override_settings(MEDIA_ROOT=cls.media_root)
        cls.media_override.enable()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.media_override.disable()
        shutil.rmtree(cls.media_root, ignore_errors=True)
        super().tearDownClass()

    def seed(self) -> None:
        call_command("seed_demo", stdout=StringIO())

    def counts(self) -> dict[str, int]:
        return {
            "users": User.objects.count(),
            "clubs": Club.objects.count(),
            "memberships": Membership.objects.count(),
            "announcements": ClubAnnouncement.objects.count(),
            "events": Event.objects.count(),
            "registrations": EventRegistration.objects.count(),
            "waitlist": EventWaitlistEntry.objects.count(),
            "resources": Resource.objects.count(),
            "bookmarks": Bookmark.objects.count(),
            "sessions": TutoringSession.objects.count(),
            "bookings": Booking.objects.count(),
            "notifications": Notification.objects.count(),
            "student_profiles": StudentProfile.objects.count(),
        }

    def test_every_model_of_every_app_has_rows(self) -> None:
        self.seed()
        for label in PROJECT_APPS:
            for model in apps.get_app_config(label).get_models():
                self.assertGreater(model.objects.count(), 0, model.__name__)

    def test_one_demo_account_per_language(self) -> None:
        self.seed()
        languages = set(
            User.objects.filter(email__startswith="demo.").values_list(
                "preferred_language", flat=True
            )
        )
        self.assertEqual(languages, {"en", "ru", "kk"})

    def test_flush_starts_from_an_empty_database(self) -> None:
        User.objects.create_user(email="leftover@example.com", password="x-Long-pass-1")
        call_command("seed_demo", "--flush", stdout=StringIO())
        self.assertFalse(User.objects.filter(email="leftover@example.com").exists())
        self.assertTrue(User.objects.filter(email="demo.student@example.com").exists())

    def test_every_app_gets_data(self) -> None:
        self.seed()
        counts = self.counts()
        for name in ("clubs", "events", "resources", "sessions", "waitlist"):
            self.assertGreater(counts[name], 0, name)
        # one full event to show waitlist_available, one already started for check-in
        self.assertTrue(any(event.available_spots == 0 for event in Event.objects.all()))
        self.assertTrue(any(event.has_started for event in Event.objects.all()))
        self.assertTrue(Membership.objects.filter(status=Membership.Status.PENDING).exists())

    def test_notifications_of_every_kind_read_and_unread(self) -> None:
        self.seed()
        kinds = set(Notification.objects.values_list("kind", flat=True))
        self.assertEqual(kinds, set(Notification.Kind.values))
        own = Notification.objects.filter(user__email="demo.student@example.com")
        self.assertTrue(own.filter(read_at__isnull=True).exists())
        self.assertTrue(own.filter(read_at__isnull=False).exists())

    def test_cancelling_a_full_event_promotes_the_waitlisted_student(self) -> None:
        self.seed()
        event = Event.objects.get(title="Hackathon kickoff")
        self.assertEqual(event.available_spots, 0)

        cancel_registration(event.pk, User.objects.get(email="demo.student@example.com").pk)
        promote_from_waitlist(event.pk)

        promoted = event.registrations.active().filter(student__email="demo.student4@example.com")
        self.assertTrue(promoted.exists())

        # the next rehearsal starts from the same state
        self.seed()
        self.assertEqual(event.registrations.active().count(), 2)
        self.assertFalse(promoted.exists())
        self.assertEqual(event.waitlist.active().count(), 1)

    def test_second_run_changes_nothing(self) -> None:
        self.seed()
        first = self.counts()
        self.seed()
        self.assertEqual(self.counts(), first)

    def test_demo_accounts_can_log_in(self) -> None:
        self.seed()
        client = APIClient()
        for email in ("demo.student@example.com", "demo.student3@example.com"):
            response = client.post(
                "/api/v1/users/auth/login/",
                {"email": email, "password": "CampusHubDemo2026!"},
                format="json",
            )
            self.assertEqual(response.status_code, 200, email)
            self.assertIn("access", response.data)

    def test_library_files_are_real(self) -> None:
        self.seed()
        resource = Resource.objects.get(title="Calculus I lecture notes")
        with resource.file.open("rb") as file:
            self.assertTrue(file.read(5).startswith(b"%PDF-"))
        self.assertEqual(resource.page_count, 3)
