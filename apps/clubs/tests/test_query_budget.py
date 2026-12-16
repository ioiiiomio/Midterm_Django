from django.urls import reverse
from rest_framework.test import APITestCase

from apps.abstracts.testing import QueryBudgetMixin
from apps.clubs.models import Club, ClubAnnouncement, Membership
from apps.users.tests.helpers import bearer, make_user


class ClubsQueryBudgetTests(QueryBudgetMixin, APITestCase):
    def setUp(self) -> None:
        self.president = make_user(email="pres@kbtu.kz")
        self.member = make_user(email="member@kbtu.kz")
        self.client.credentials(HTTP_AUTHORIZATION=bearer(self.president))
        self.club = Club.objects.create(
            name="Main Club",
            category=Club.Category.ACADEMIC,
            description="Main club description",
            president=self.president,
        )
        Membership.objects.create(
            club=self.club,
            user=self.president,
            status=Membership.Status.APPROVED,
            role=Membership.Role.PRESIDENT,
        )

    def test_club_list_query_budget(self) -> None:
        def make_club(index: int) -> Club:
            owner = make_user(email=f"owner{index}@kbtu.kz")
            club = Club.objects.create(
                name=f"Club {index}",
                category=Club.Category.SCIENCE,
                description="Test club",
                president=owner,
            )
            Membership.objects.create(
                club=club,
                user=owner,
                status=Membership.Status.APPROVED,
                role=Membership.Role.PRESIDENT,
            )
            return club

        self.assert_constant_queries(reverse("clubs_api:club-list"), make_club)

    def test_club_detail_query_budget_with_pinned_announcements(self) -> None:
        def make_pinned_announcement(index: int) -> ClubAnnouncement:
            return ClubAnnouncement.objects.create(
                club=self.club,
                author=self.president,
                title=f"Pinned {index}",
                body="Important update",
                is_pinned=True,
            )

        url = reverse("clubs_api:club-detail", args=[self.club.pk])
        self.assert_constant_queries(url, make_pinned_announcement, extra_rows=10)

    def test_membership_list_query_budget(self) -> None:
        def make_membership(index: int) -> Membership:
            user = make_user(email=f"student{index}@kbtu.kz")
            return Membership.objects.create(
                club=self.club,
                user=user,
                status=Membership.Status.APPROVED,
                role=Membership.Role.MEMBER,
            )

        self.assert_constant_queries(reverse("clubs_api:membership-list"), make_membership)

    def test_announcement_list_query_budget(self) -> None:
        def make_announcement(index: int) -> ClubAnnouncement:
            return ClubAnnouncement.objects.create(
                club=self.club,
                author=self.president,
                title=f"Announcement {index}",
                body="Details here",
                is_pinned=(index % 2 == 0),
            )

        url = f"{reverse('clubs_api:announcement-list')}?club={self.club.pk}"
        self.assert_constant_queries(url, make_announcement)
