from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.users.models import User

from .models import Club, ClubAnnouncement, Membership


PASSWORD = "Campus-Hub-2026!"


def make_user(email: str, **kwargs: object) -> User:
    return User.objects.create_user(
        email=email, password=PASSWORD, first_name="Test", last_name="User", **kwargs
    )


class ClubsTestCase(TestCase):
    """A club created through the view by its president, and one more student."""

    def setUp(self) -> None:
        self.president = make_user("president@kbtu.kz")
        self.student = make_user("student@kbtu.kz")
        self.client.force_login(self.president)
        self.client.post(
            reverse("clubs:create"),
            {"name": "Chess Club", "description": "We play chess", "category": "academic"},
        )
        self.club = Club.objects.get(name="Chess Club")
        self.client.force_login(self.student)

    def join(self) -> None:
        self.client.post(reverse("clubs:join", args=[self.club.pk]))

    def membership(self) -> Membership:
        return Membership.objects.get(club=self.club, user=self.student)

    def decide(self, action: str) -> None:
        self.client.force_login(self.president)
        url = reverse("clubs:manage_request", args=[self.membership().pk, action])
        self.client.post(url)
        self.client.force_login(self.student)


class CreateClubTests(ClubsTestCase):
    def test_creator_is_president_member(self) -> None:
        membership = Membership.objects.get(club=self.club, user=self.president)
        self.assertEqual(membership.status, Membership.Status.APPROVED)
        self.assertEqual(membership.role, Membership.Role.PRESIDENT)

    def test_duplicate_active_name_is_a_form_error(self) -> None:
        response = self.client.post(
            reverse("clubs:create"),
            {"name": "Chess Club", "description": "Again", "category": "academic"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Club.objects.filter(name="Chess Club").count(), 1)


class JoinTests(ClubsTestCase):
    def test_join_creates_pending_request(self) -> None:
        self.join()
        self.assertEqual(self.membership().status, Membership.Status.PENDING)
        self.assertEqual(self.membership().role, Membership.Role.MEMBER)

    def test_president_approves(self) -> None:
        self.join()
        self.decide("approve")
        self.assertEqual(self.membership().status, Membership.Status.APPROVED)

    def test_other_user_cannot_approve(self) -> None:
        self.join()
        url = reverse("clubs:manage_request", args=[self.membership().pk, "approve"])
        self.client.post(url)
        self.assertEqual(self.membership().status, Membership.Status.PENDING)

    def test_handled_request_cannot_be_changed_again(self) -> None:
        self.join()
        self.decide("reject")
        self.decide("approve")
        self.assertEqual(self.membership().status, Membership.Status.REJECTED)


class ReapplyTests(ClubsTestCase):
    def test_rejected_user_waits_for_cooldown(self) -> None:
        self.join()
        self.decide("reject")

        self.join()

        self.assertEqual(self.membership().status, Membership.Status.REJECTED)
        self.assertFalse(self.membership().can_reapply())

    def test_rejected_user_can_apply_after_cooldown(self) -> None:
        self.join()
        self.decide("reject")
        long_ago = timezone.now() - Membership.REAPPLY_COOLDOWN - timedelta(minutes=1)
        Membership.objects.filter(pk=self.membership().pk).update(updated_at=long_ago)

        self.join()

        self.assertEqual(self.membership().status, Membership.Status.PENDING)

    def test_left_member_can_apply_again_right_away(self) -> None:
        self.join()
        self.decide("approve")
        Membership.objects.filter(pk=self.membership().pk).update(status=Membership.Status.LEFT)

        self.join()

        self.assertEqual(self.membership().status, Membership.Status.PENDING)

    def test_pending_request_is_not_duplicated(self) -> None:
        self.join()
        self.join()
        self.assertEqual(Membership.objects.filter(club=self.club, user=self.student).count(), 1)


class DeleteTests(ClubsTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.force_login(self.president)
        self.client.post(reverse("clubs:delete", args=[self.club.pk]))

    def test_delete_is_soft(self) -> None:
        self.club.refresh_from_db()
        self.assertIsNotNone(self.club.deleted_at)

    def test_deleted_club_is_hidden(self) -> None:
        response = self.client.get(reverse("clubs:detail", args=[self.club.pk]))
        self.assertEqual(response.status_code, 404)
        self.assertNotContains(self.client.get(reverse("clubs:list")), "Chess Club")

    def test_deleted_club_frees_its_name(self) -> None:
        self.client.post(
            reverse("clubs:create"),
            {"name": "Chess Club", "description": "New one", "category": "academic"},
        )
        self.assertEqual(Club.objects.active().filter(name="Chess Club").count(), 1)


class AnnouncementTests(ClubsTestCase):
    def test_pinned_first_then_newest(self) -> None:
        old = ClubAnnouncement.objects.create(
            club=self.club, author=self.president, title="Old", body="..."
        )
        pinned = ClubAnnouncement.objects.create(
            club=self.club, author=self.president, title="Pinned", body="...", is_pinned=True
        )
        new = ClubAnnouncement.objects.create(
            club=self.club, author=self.president, title="New", body="..."
        )
        self.assertEqual(list(self.club.announcements.all()), [pinned, new, old])
