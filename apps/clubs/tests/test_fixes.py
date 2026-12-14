"""Fixes C1-C8 from the final code review (card E0-09)."""

from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework import status

from apps.abstracts.testing import QueryBudgetMixin, RedisTestMixin
from apps.clubs.models import Club, Membership
from apps.clubs.tests.test_api import ClubsAPITestCase
from apps.users.tests.helpers import make_user


class NonNumericClubIdTests(ClubsAPITestCase):
    def test_announcements_with_text_club_id_is_403_not_500(self) -> None:  # C1
        response = self.api.get(reverse("clubs_api:announcement-list"), {"club": "abc"})

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)


class ClubListCacheKeyTests(RedisTestMixin, ClubsAPITestCase):
    def test_page_size_and_ordering_are_part_of_the_cache_key(self) -> None:  # C2, C3
        for name in ("Art Club", "Zoology Club"):
            Club.objects.create(name=name, category="academic", president=self.president)
        url = reverse("clubs_api:club-list")

        self.assertEqual(len(self.api.get(url, {"page_size": 1}).data["results"]), 1)
        self.assertEqual(len(self.api.get(url, {"page_size": 2}).data["results"]), 2)
        names = [club["name"] for club in self.api.get(url, {"ordering": "-name"}).data["results"]]
        self.assertEqual(names, sorted(names, reverse=True))


class MembershipOrderingTests(ClubsAPITestCase):
    def test_memberships_have_a_default_order(self) -> None:  # C5
        self.assertEqual(Membership._meta.ordering, ("-joined_at", "id"))


class KickCooldownTests(ClubsAPITestCase):
    def kick(self) -> None:
        self.join()
        self.decide("approve")
        self.api.force_authenticate(user=self.president)
        self.api.delete(reverse("clubs_api:membership-detail", args=[self.membership().pk]))
        self.api.force_authenticate(user=self.student)

    def test_kicked_member_waits_a_week(self) -> None:  # C7
        self.kick()

        response = self.join()

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("removed", str(response.data["detail"]))

    def test_kicked_member_can_apply_after_the_cooldown(self) -> None:
        self.kick()
        Membership.objects.filter(pk=self.membership().pk).update(
            deleted_at=timezone.now() - Membership.REAPPLY_COOLDOWN - timedelta(minutes=1)
        )

        response = self.join()

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        membership = self.membership()
        self.assertIsNone(membership.deleted_at)
        self.assertEqual(membership.status, Membership.Status.PENDING)


class ChangeRoleChoicesTests(ClubsAPITestCase):
    def test_president_is_not_a_valid_role_here(self) -> None:  # C8
        self.join()
        self.decide("approve")
        self.api.force_authenticate(user=self.president)

        response = self.api.post(
            reverse("clubs_api:membership-change-role", args=[self.membership().pk]),
            {"role": "president"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)


class ClubsAdminTests(QueryBudgetMixin, TestCase):  # C6
    def setUp(self) -> None:
        self.admin = make_user(email="root@kbtu.kz", is_staff=True, is_superuser=True)
        self.client.force_login(self.admin)
        self.club = Club.objects.create(name="Chess", category="academic", president=self.admin)

    def test_approve_action_handles_only_pending_requests(self) -> None:
        pending = Membership.objects.create(club=self.club, user=make_user(email="a@kbtu.kz"))
        rejected = Membership.objects.create(
            club=self.club, user=make_user(email="b@kbtu.kz"), status=Membership.Status.REJECTED
        )

        self.client.post(
            "/admin/clubs/membership/",
            {"action": "approve_requests", "_selected_action": [pending.pk, rejected.pk]},
        )

        pending.refresh_from_db()
        rejected.refresh_from_db()
        self.assertEqual(pending.status, Membership.Status.APPROVED)
        self.assertEqual(rejected.status, Membership.Status.REJECTED)

    def test_membership_list_query_count_is_flat(self) -> None:
        def make_membership(number: int) -> Membership:
            return Membership.objects.create(
                club=self.club, user=make_user(email=f"m{number}@kbtu.kz")
            )

        self.assert_constant_queries("/admin/clubs/membership/", make_membership)
