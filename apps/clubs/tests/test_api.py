from datetime import timedelta

from django.core import mail
from django.urls import reverse
from django.utils import timezone, translation
from redis.exceptions import RedisError
from rest_framework import status
from rest_framework.response import Response
from rest_framework.test import APIClient, APITestCase

from apps.abstracts.cache import invalidate_prefix, make_key
from apps.abstracts.testing import ClearRateLimitsMixin, RedisTestMixin
from apps.clubs.cache import get_cached_members_count
from apps.clubs.models import Club, ClubAnnouncement, Membership
from apps.clubs.tasks import (
    broadcast_announcement,
    expire_stale_join_requests,
    notify_applicant_decision,
    notify_president_new_request,
)
from apps.users.models import Notification, User
from apps.users.tests.helpers import CeleryEagerMixin


PASSWORD = "Campus-Hub-2026!"


def make_user(email: str, **kwargs: object) -> User:
    return User.objects.create_user(
        email=email,
        password=PASSWORD,
        first_name="Test",
        last_name="User",
        **kwargs,
    )


class ClubsAPITestCase(ClearRateLimitsMixin, APITestCase):
    """A club created through the DRF API by its president, and one more student."""

    def setUp(self) -> None:
        super().setUp()
        try:
            invalidate_prefix("clubs:")
        except RedisError:
            pass

        self.president = make_user("president@kbtu.kz")
        self.student = make_user("student@kbtu.kz")
        self.api = APIClient()

        self.api.force_authenticate(user=self.president)
        self.api.post(
            reverse("clubs_api:club-list"),
            {"name": "Chess Club", "description": "We play chess", "category": "academic"},
            format="json",
        )
        self.club = Club.objects.get(name="Chess Club")
        self.api.force_authenticate(user=self.student)

    def join(self) -> Response:
        return self.api.post(reverse("clubs_api:club-join", args=[self.club.pk]))

    def membership(self) -> Membership:
        return Membership.objects.get(club=self.club, user=self.student)

    def decide(self, action: str) -> Response:
        self.api.force_authenticate(user=self.president)
        url = reverse(f"clubs_api:membership-{action}", args=[self.membership().pk])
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
            reverse("clubs_api:club-list"),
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
        url = reverse("clubs_api:membership-approve", args=[self.membership().pk])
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
        self.api.post(reverse("clubs_api:club-leave", args=[self.club.pk]))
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
        response = self.api.post(reverse("clubs_api:club-leave", args=[self.club.pk]))
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_transfer_presidency_updates_roles_and_club_president(self) -> None:
        self.join()
        self.decide("approve")

        self.api.force_authenticate(user=self.president)
        response = self.api.post(
            reverse("clubs_api:club-transfer-presidency", args=[self.club.pk]),
            {"user_id": self.student.pk},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.club.refresh_from_db()
        self.assertEqual(self.club.president_id, self.student.pk)
        self.assertEqual(self.membership().role, Membership.Role.PRESIDENT)
        old_president_membership = Membership.objects.get(club=self.club, user=self.president)
        self.assertEqual(old_president_membership.role, Membership.Role.MEMBER)

    def test_president_promotes_member_to_officer(self) -> None:
        self.join()
        self.decide("approve")
        self.api.force_authenticate(user=self.president)
        response = self.api.post(
            reverse("clubs_api:membership-change-role", args=[self.membership().pk]),
            {"role": Membership.Role.OFFICER},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(self.membership().role, Membership.Role.OFFICER)

    def test_member_cannot_change_roles(self) -> None:
        self.join()
        self.decide("approve")
        response = self.api.post(
            reverse("clubs_api:membership-change-role", args=[self.membership().pk]),
            {"role": Membership.Role.OFFICER},
            format="json",
        )
        self.assertIn(
            response.status_code, (status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND)
        )
        self.assertEqual(self.membership().role, Membership.Role.MEMBER)

    def test_president_kicks_member_softly(self) -> None:
        self.join()
        self.decide("approve")
        membership_id = self.membership().pk
        self.api.force_authenticate(user=self.president)
        response = self.api.delete(
            reverse("clubs_api:membership-detail", args=[membership_id])
        )
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertIsNotNone(Membership.objects.get(pk=membership_id).deleted_at)

    def test_member_cannot_kick(self) -> None:
        self.join()
        self.decide("approve")
        president_membership = Membership.objects.get(club=self.club, user=self.president)
        response = self.api.delete(
            reverse("clubs_api:membership-detail", args=[president_membership.pk])
        )
        self.assertIn(
            response.status_code, (status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND)
        )
        president_membership.refresh_from_db()
        self.assertIsNone(president_membership.deleted_at)


class DeleteTests(ClubsAPITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.api.force_authenticate(user=self.president)
        self.api.delete(reverse("clubs_api:club-detail", args=[self.club.pk]))

    def test_delete_is_soft(self) -> None:
        self.club.refresh_from_db()
        self.assertIsNotNone(self.club.deleted_at)

    def test_deleted_club_is_hidden(self) -> None:
        response = self.api.get(reverse("clubs_api:club-detail", args=[self.club.pk]))
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        list_response = self.api.get(reverse("clubs_api:club-list"))
        results = list_response.data.get("results", list_response.data)
        self.assertEqual(results, [])

    def test_deleted_club_frees_its_name(self) -> None:
        response = self.api.post(
            reverse("clubs_api:club-list"),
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
            reverse("clubs_api:announcement-list"),
            {"club": self.club.pk, "title": "Hi", "body": "Body"},
            format="json",
        )
        # 403 from IsClubMember / officer check. It used to be 405 only because the
        # club ViewSet was registered at "" and its <pk>/ route swallowed
        # "announcements/", so this permission was never reached.
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_president_can_post_announcement(self) -> None:
        self.api.force_authenticate(user=self.president)
        response = self.api.post(
            reverse("clubs_api:announcement-list"),
            {"club": self.club.pk, "title": "Meeting", "body": "Friday 18:00"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

    def test_non_member_cannot_read_announcements(self) -> None:
        ClubAnnouncement.objects.create(
            club=self.club, author=self.president, title="Members only", body="..."
        )
        response = self.api.get(
            reverse("clubs_api:announcement-list"), {"club": self.club.pk}
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_approved_member_can_read_announcements(self) -> None:
        ClubAnnouncement.objects.create(
            club=self.club, author=self.president, title="Members only", body="..."
        )
        self.join()
        self.decide("approve")
        response = self.api.get(
            reverse("clubs_api:announcement-list"), {"club": self.club.pk}
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 1)


class RedisCacheAndRateLimitTests(RedisTestMixin, ClubsAPITestCase):
    def test_club_list_cached_and_invalidated_on_create(self) -> None:
        url = reverse("clubs_api:club-list")
        first = self.api.get(url)
        self.assertEqual(first.status_code, status.HTTP_200_OK)

        with self.assertNumQueries(0):
            second = self.api.get(url)
        self.assertEqual(second.data, first.data)

        self.api.force_authenticate(user=self.president)
        create_res = self.api.post(
            url,
            {"name": "Robotics Club", "description": "Robots", "category": "science"},
            format="json",
        )
        self.assertEqual(create_res.status_code, status.HTTP_201_CREATED)

        third = self.api.get(url)
        results = third.data.get("results", third.data)
        self.assertEqual(len(results), 2)

    def test_members_count_cache_updates_on_approve_kick_and_leave(self) -> None:
        self.assertEqual(get_cached_members_count(self.club.pk), 1)
        with self.assertNumQueries(0):
            self.assertEqual(get_cached_members_count(self.club.pk), 1)

        self.join()
        self.decide("approve")
        self.assertEqual(get_cached_members_count(self.club.pk), 2)

        self.api.post(reverse("clubs_api:club-leave", args=[self.club.pk]))
        self.assertEqual(get_cached_members_count(self.club.pk), 1)

        self.join()
        self.decide("approve")
        self.assertEqual(get_cached_members_count(self.club.pk), 2)

        self.api.force_authenticate(user=self.president)
        kick_res = self.api.delete(
            reverse("clubs_api:membership-detail", args=[self.membership().pk]),
        )
        self.assertEqual(kick_res.status_code, status.HTTP_204_NO_CONTENT)
        self.assertEqual(get_cached_members_count(self.club.pk), 1)
        self.assertEqual(
            make_key("clubs", "members_count", self.club.pk),
            f"clubs:members_count:{self.club.pk}",
        )

    def test_join_rate_limit_returns_429_on_sixth_request(self) -> None:
        for _ in range(5):
            self.join()
        sixth = self.join()
        self.assertEqual(sixth.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertIn("Retry-After", sixth.headers)

    def test_create_club_rate_limit_returns_429_on_eleventh_request(self) -> None:
        self.api.force_authenticate(user=self.president)
        url = reverse("clubs_api:club-list")
        for idx in range(9):
            res = self.api.post(
                url,
                {"name": f"Club {idx}", "description": "Desc", "category": "social"},
                format="json",
            )
            self.assertEqual(res.status_code, status.HTTP_201_CREATED)

        eleventh = self.api.post(
            url,
            {"name": "Club Overflow", "description": "Desc", "category": "social"},
            format="json",
        )
        self.assertEqual(eleventh.status_code, status.HTTP_429_TOO_MANY_REQUESTS)


class CeleryTaskTests(CeleryEagerMixin, ClubsAPITestCase):
    def test_notify_president_new_request(self) -> None:
        self.join()
        mail.outbox.clear()

        notify_president_new_request(self.membership().pk)

        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.president.email])
        self.assertTrue(
            Notification.objects.filter(
                user=self.president,
                kind=Notification.Kind.CLUBS,
            ).exists()
        )

    def test_notify_applicant_decision_for_approve_and_reject(self) -> None:
        self.join()
        self.decide("approve")
        mail.outbox.clear()

        notify_applicant_decision(self.membership().pk)

        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.student.email])
        self.assertIn("approved", mail.outbox[0].subject.lower())

    def test_broadcast_announcement_notifies_approved_members_only(self) -> None:
        other_student = make_user("pending@kbtu.kz")
        Membership.objects.create(
            club=self.club,
            user=other_student,
            status=Membership.Status.PENDING,
        )
        self.join()
        self.decide("approve")

        announcement = ClubAnnouncement.objects.create(
            club=self.club,
            author=self.president,
            title="Tournament",
            body="Friday at 18:00",
        )
        mail.outbox.clear()

        broadcast_announcement(announcement.pk)

        recipients = {email for msg in mail.outbox for email in msg.to}
        self.assertEqual(recipients, {self.president.email, self.student.email})
        self.assertNotIn(other_student.email, recipients)

    def test_expire_stale_join_requests_expires_15_day_old_only(self) -> None:
        fresh_student = make_user("fresh@kbtu.kz")
        stale_membership = Membership.objects.create(
            club=self.club,
            user=self.student,
            status=Membership.Status.PENDING,
        )
        fresh_membership = Membership.objects.create(
            club=self.club,
            user=fresh_student,
            status=Membership.Status.PENDING,
        )
        Membership.objects.filter(pk=stale_membership.pk).update(
            updated_at=timezone.now() - timedelta(days=15)
        )
        mail.outbox.clear()

        expired_count = expire_stale_join_requests()

        self.assertEqual(expired_count, 1)
        stale_membership.refresh_from_db()
        fresh_membership.refresh_from_db()
        self.assertEqual(stale_membership.status, Membership.Status.EXPIRED)
        self.assertEqual(fresh_membership.status, Membership.Status.PENDING)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.student.email])
        self.assertTrue(
            Notification.objects.filter(
                user=self.student,
                kind=Notification.Kind.CLUBS,
            ).exists()
        )


class ClubsLocalizationTests(CeleryEagerMixin, ClubsAPITestCase):
    def test_permission_errors_and_notifications_translated(self) -> None:
        url = reverse("clubs_api:club-detail", args=[self.club.pk])
        for language in ("en", "ru", "kk"):
            with translation.override(language):
                response = self.api.patch(
                    url, {"name": "Hacked"}, format="json", HTTP_ACCEPT_LANGUAGE=language
                )
                self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
                if language != "en":
                    self.assertNotIn("Only the club president", str(response.data))

        self.president.preferred_language = "kk"
        self.president.save(update_fields=["preferred_language"])
        self.join()
        mail.outbox.clear()

        notify_president_new_request(self.membership().pk)

        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("мүшелікке жаңа өтінім", mail.outbox[0].subject)
