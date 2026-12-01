from datetime import timedelta

from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.response import Response
from rest_framework.test import APIClient, APITestCase

from apps.clubs.models import Club, ClubAnnouncement, Membership
from apps.users.models import User


PASSWORD = "Campus-Hub-2026!"


def make_user(email: str, **kwargs: object) -> User:
    return User.objects.create_user(
        email=email,
        password=PASSWORD,
        first_name="Test",
        last_name="User",
        **kwargs,
    )


class ClubsAPITestCase(APITestCase):
    """A club created through the DRF API by its president, and one more student."""

    def setUp(self) -> None:
        self.president = make_user("president@kbtu.kz")
        self.student = make_user("student@kbtu.kz")
        self.api = APIClient()

        self.api.force_authenticate(user=self.president)
        self.api.post(
            reverse("clubs:club-list"),
            {"name": "Chess Club", "description": "We play chess", "category": "academic"},
            format="json",
        )
        self.club = Club.objects.get(name="Chess Club")
        self.api.force_authenticate(user=self.student)

    def join(self) -> Response:
        return self.api.post(reverse("clubs:club-join", args=[self.club.pk]))

    def membership(self) -> Membership:
        return Membership.objects.get(club=self.club, user=self.student)

    def decide(self, action: str) -> Response:
        self.api.force_authenticate(user=self.president)
        url = reverse(f"clubs:membership-{action}", args=[self.membership().pk])
        response = self.api.post(url)
        self.api.force_authenticate(user=self.student)
        return response


class CreateClubTests(ClubsAPITestCase):
    def test_creator_is_president_member(self) -> None:
        membership = Membership.objects.get(club=self.club, user=self.president)
        self.assertEqual(membership.status, Membership.Status.APPROVED)
        self.assertEqual(membership.role, Membership.Role.PRESIDENT)

    def test_duplicate_active_name_returns_400(self) -> None:
        response = self.api.post(
            reverse("clubs:club-list"),
            {"name": "Chess Club", "description": "Again", "category": "academic"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(Club.objects.filter(name="Chess Club").count(), 1)


class JoinTests(ClubsAPITestCase):
    def test_join_creates_pending_request(self) -> None:
        response = self.join()
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(self.membership().status, Membership.Status.PENDING)
        self.assertEqual(self.membership().role, Membership.Role.MEMBER)

    def test_president_approves(self) -> None:
        self.join()
        response = self.decide("approve")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(self.membership().status, Membership.Status.APPROVED)

    def test_other_user_cannot_approve(self) -> None:
        self.join()
        url = reverse("clubs:membership-approve", args=[self.membership().pk])
        response = self.api.post(url)
        self.assertIn(response.status_code, (status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND))
        self.assertEqual(self.membership().status, Membership.Status.PENDING)

    def test_handled_request_cannot_be_changed_again(self) -> None:
        self.join()
        self.decide("reject")
        response = self.decide("approve")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(self.membership().status, Membership.Status.REJECTED)


class ReapplyTests(ClubsAPITestCase):
    def test_rejected_user_waits_for_cooldown(self) -> None:
        self.join()
        self.decide("reject")

        response = self.join()

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(self.membership().status, Membership.Status.REJECTED)
        self.assertFalse(self.membership().can_reapply())

    def test_rejected_user_can_apply_after_cooldown(self) -> None:
        self.join()
        self.decide("reject")
        long_ago = timezone.now() - Membership.REAPPLY_COOLDOWN - timedelta(minutes=1)
        Membership.objects.filter(pk=self.membership().pk).update(updated_at=long_ago)

        response = self.join()

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(self.membership().status, Membership.Status.PENDING)

    def test_left_member_can_apply_again_right_away(self) -> None:
        self.join()
        self.decide("approve")
        self.api.post(reverse("clubs:club-leave", args=[self.club.pk]))
        self.assertEqual(self.membership().status, Membership.Status.LEFT)

        response = self.join()

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(self.membership().status, Membership.Status.PENDING)

    def test_pending_request_is_not_duplicated(self) -> None:
        self.join()
        response = self.join()
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(Membership.objects.filter(club=self.club, user=self.student).count(), 1)


class RoleAndTransferTests(ClubsAPITestCase):
    def test_president_cannot_leave_before_transfer(self) -> None:
        self.api.force_authenticate(user=self.president)
        response = self.api.post(reverse("clubs:club-leave", args=[self.club.pk]))
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_transfer_presidency_updates_roles_and_club_president(self) -> None:
        self.join()
        self.decide("approve")

        self.api.force_authenticate(user=self.president)
        response = self.api.post(
            reverse("clubs:club-transfer-presidency", args=[self.club.pk]),
            {"user_id": self.student.pk},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.club.refresh_from_db()
        self.assertEqual(self.club.president_id, self.student.pk)
        self.assertEqual(self.membership().role, Membership.Role.PRESIDENT)
        old_president_membership = Membership.objects.get(club=self.club, user=self.president)
        self.assertEqual(old_president_membership.role, Membership.Role.MEMBER)


class DeleteTests(ClubsAPITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.api.force_authenticate(user=self.president)
        self.api.delete(reverse("clubs:club-detail", args=[self.club.pk]))

    def test_delete_is_soft(self) -> None:
        self.club.refresh_from_db()
        self.assertIsNotNone(self.club.deleted_at)

    def test_deleted_club_is_hidden(self) -> None:
        response = self.api.get(reverse("clubs:club-detail", args=[self.club.pk]))
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        list_response = self.api.get(reverse("clubs:club-list"))
        results = list_response.data.get("results", list_response.data)
        self.assertEqual(results, [])

    def test_deleted_club_frees_its_name(self) -> None:
        response = self.api.post(
            reverse("clubs:club-list"),
            {"name": "Chess Club", "description": "New one", "category": "academic"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(Club.objects.active().filter(name="Chess Club").count(), 1)


class AnnouncementTests(ClubsAPITestCase):
    def test_pinned_first_then_newest(self) -> None:
        old = ClubAnnouncement.objects.create(
            club=self.club, author=self.president, title="Old", body="..."
        )
        ClubAnnouncement.objects.filter(pk=old.pk).update(
            created_at=timezone.now() - timedelta(minutes=1)
        )
        pinned = ClubAnnouncement.objects.create(
            club=self.club, author=self.president, title="Pinned", body="...", is_pinned=True
        )
        new = ClubAnnouncement.objects.create(
            club=self.club, author=self.president, title="New", body="..."
        )
        self.assertEqual(list(self.club.announcements.all()), [pinned, new, old])

    def test_regular_member_cannot_post_announcement(self) -> None:
        self.join()
        self.decide("approve")
        response = self.api.post(
            reverse("clubs:announcement-list"),
            {"club": self.club.pk, "title": "Hi", "body": "Body"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_405_METHOD_NOT_ALLOWED)
