from django.test import TestCase

from apps.abstracts.testing import QueryBudgetMixin
from apps.users.models import Notification, StudentProfile, User
from apps.users.tests.helpers import make_user


class UsersAdminQueryTests(QueryBudgetMixin, TestCase):
    """Admin lists that show the user column must not query once per row (fix U2)."""

    def setUp(self) -> None:
        admin = make_user(email="root@kbtu.kz", is_staff=True, is_superuser=True)
        self.client.force_login(admin)

    def test_notification_list(self) -> None:
        def make_notification(number: int) -> Notification:
            user = make_user(email=f"n{number}@kbtu.kz")
            return Notification.objects.create(user=user, title=f"Notice {number}")

        self.assert_constant_queries("/admin/users/notification/", make_notification)

    def test_student_profile_list(self) -> None:
        def make_profile(number: int) -> StudentProfile:
            user = make_user(email=f"s{number}@kbtu.kz", role=User.Role.STUDENT)
            return StudentProfile.objects.create(
                user=user, student_id=f"24B{number:06d}", faculty="SITE", year_of_study=2
            )

        self.assert_constant_queries("/admin/users/studentprofile/", make_profile)
