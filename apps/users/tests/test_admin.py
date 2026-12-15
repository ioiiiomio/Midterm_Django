from datetime import timedelta

from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.abstracts.testing import QueryBudgetMixin
from apps.users.models import Notification, StudentProfile, User
from apps.users.tests.helpers import PASSWORD, make_user


class UsersAdminTestCase(TestCase):
    """Logged in to /admin/ as a superuser."""

    def setUp(self) -> None:
        self.admin = make_user(
            email="root@kbtu.kz", role=User.Role.ADMIN, is_staff=True, is_superuser=True
        )
        self.client.force_login(self.admin)

    def run_action(self, model: str, name: str, *rows: object) -> list[str]:
        """Run an admin list action on the rows; returns the messages shown after it."""
        response = self.client.post(
            reverse(f"admin:users_{model}_changelist"),
            {"action": name, "_selected_action": [row.pk for row in rows]},
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        for row in rows:
            row.refresh_from_db()
        return [str(message) for message in response.context["messages"]]


class UsersAdminQueryTests(QueryBudgetMixin, UsersAdminTestCase):
    """Admin lists that show the user column must not query once per row (fix U2)."""

    def make_profile(self, number: int) -> StudentProfile:
        user = make_user(email=f"s{number}@kbtu.kz", role=User.Role.STUDENT)
        return StudentProfile.objects.create(
            user=user, student_id=f"24B{number:06d}", faculty="SITE", year_of_study=2
        )

    def make_notification(self, number: int) -> Notification:
        user = make_user(email=f"n{number}@kbtu.kz")
        return Notification.objects.create(user=user, title=f"Notice {number}")

    def test_user_list(self) -> None:
        self.assert_constant_queries("/admin/users/user/", self.make_profile)

    def test_notification_list(self) -> None:
        self.assert_constant_queries("/admin/users/notification/", self.make_notification)

    def test_student_profile_list(self) -> None:
        self.assert_constant_queries("/admin/users/studentprofile/", self.make_profile)


class UserAdminFormTests(UsersAdminTestCase):
    ADD_URL = "/admin/users/user/add/"

    def add_user(self, email: str) -> object:
        return self.client.post(
            self.ADD_URL,
            {
                "email": email,
                "first_name": "Aru",
                "last_name": "Sadykova",
                "role": User.Role.STUDENT,
                "preferred_language": User.Language.KK,
                "is_email_verified": "on",
                "password1": PASSWORD,
                "password2": PASSWORD,
            },
        )

    def test_added_user_is_lowercase_and_can_log_in(self) -> None:
        self.add_user("Aru@KBTU.kz")

        user = User.objects.get(email="aru@kbtu.kz")
        self.assertTrue(user.is_email_verified)
        self.assertEqual(user.preferred_language, User.Language.KK)
        self.assertTrue(user.check_password(PASSWORD))

    def test_same_email_in_another_case_is_a_form_error(self) -> None:
        # used to create a second account, and then login crashed for both
        make_user(email="aru@kbtu.kz")

        response = self.add_user("ARU@kbtu.kz")

        self.assertEqual(response.status_code, 200)
        self.assertIn("email", response.context["adminform"].form.errors)
        self.assertEqual(User.objects.filter(email__iexact="aru@kbtu.kz").count(), 1)

    def test_profile_inline_only_for_students(self) -> None:
        student, tutor = make_user(), make_user(email="t@kbtu.kz", role=User.Role.TUTOR)
        StudentProfile.objects.create(
            user=student, student_id="24B030001", faculty="SITE", year_of_study=2
        )

        student_page = self.client.get(f"/admin/users/user/{student.pk}/change/")
        tutor_page = self.client.get(f"/admin/users/user/{tutor.pk}/change/")

        self.assertContains(student_page, "24B030001")
        self.assertNotContains(tutor_page, "student_profile-TOTAL_FORMS")

    def test_role_of_student_with_profile_can_be_changed(self) -> None:
        student = make_user()
        StudentProfile.objects.create(
            user=student, student_id="24B030001", faculty="SITE", year_of_study=2
        )

        response = self.client.post(
            f"/admin/users/user/{student.pk}/change/",
            {
                "email": student.email,
                "first_name": student.first_name,
                "last_name": student.last_name,
                "role": User.Role.TUTOR,
                "preferred_language": student.preferred_language,
                "is_active": "on",
                "student_profile-TOTAL_FORMS": 1,
                "student_profile-INITIAL_FORMS": 1,
                "student_profile-0-id": student.student_profile.pk,
                "student_profile-0-user": student.pk,
            },
        )

        self.assertEqual(response.status_code, 302)
        student.refresh_from_db()
        self.assertEqual(student.role, User.Role.TUTOR)


class UsersAdminActionTests(UsersAdminTestCase):
    def test_soft_delete_and_restore_users(self) -> None:
        user = make_user()

        shown = self.run_action("user", "soft_delete_selected", user)
        self.assertIsNotNone(user.deleted_at)
        self.assertFalse(user.is_active)
        self.assertEqual(shown, ["Soft deleted: 1."])

        self.run_action("user", "restore_selected", user)
        self.assertIsNone(user.deleted_at)
        self.assertTrue(user.is_active)

    def test_admin_cannot_soft_delete_themselves(self) -> None:
        user = make_user()

        shown = self.run_action("user", "soft_delete_selected", user, self.admin)

        self.assertIsNotNone(user.deleted_at)
        self.assertIsNone(self.admin.deleted_at)
        self.assertEqual(shown, ["Your own account was skipped.", "Soft deleted: 1."])

    def test_verify_emails(self) -> None:
        waiting = make_user(is_email_verified=False)
        verified = make_user(email="v@kbtu.kz")

        shown = self.run_action("user", "verify_emails", waiting, verified)

        self.assertTrue(waiting.is_email_verified)
        self.assertEqual(shown, ["Emails verified: 1."])

    def test_mark_notifications_read_and_unread(self) -> None:
        user, earlier = make_user(), timezone.now() - timedelta(days=1)
        new = Notification.objects.create(user=user, title="New")
        old = Notification.objects.create(user=user, title="Old", read_at=earlier)

        shown = self.run_action("notification", "mark_read", new, old)
        self.assertIsNotNone(new.read_at)
        self.assertEqual(old.read_at, earlier)  # keeps the first read time
        self.assertEqual(shown, ["Marked as read: 1."])

        self.run_action("notification", "mark_unread", new, old)
        self.assertIsNone(new.read_at)
        self.assertIsNone(old.read_at)

    def test_soft_delete_profile_and_notification(self) -> None:
        user = make_user()
        rows = {
            "studentprofile": StudentProfile.objects.create(
                user=user, student_id="24B030001", faculty="SITE", year_of_study=2
            ),
            "notification": Notification.objects.create(user=user, title="Hello"),
        }
        for model, row in rows.items():
            with self.subTest(model):
                self.run_action(model, "soft_delete_selected", row)
                self.assertIsNotNone(row.deleted_at)
                self.run_action(model, "restore_selected", row)
                self.assertIsNone(row.deleted_at)

    def test_view_only_staff_cannot_run_actions(self) -> None:
        viewer = make_user(email="viewer@kbtu.kz", is_staff=True)
        viewer.user_permissions.add(Permission.objects.get(codename="view_user"))
        target = make_user(is_email_verified=False)
        self.client.force_login(viewer)

        for name in ("soft_delete_selected", "restore_selected", "verify_emails"):
            self.run_action("user", name, target)

        self.assertIsNone(target.deleted_at)
        self.assertFalse(target.is_email_verified)
