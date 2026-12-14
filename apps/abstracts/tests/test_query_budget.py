from django.test import TestCase
from rest_framework.test import APIClient

from apps.abstracts.testing import QueryBudgetMixin, RedisTestMixin
from apps.users.models import Notification
from apps.users.tests.helpers import bearer, make_user


class QueryBudgetExampleTests(RedisTestMixin, QueryBudgetMixin, TestCase):
    """Example for every app: copy this shape for your list and detail endpoints."""

    def setUp(self) -> None:
        super().setUp()
        self.user = make_user()
        self.client = APIClient(HTTP_AUTHORIZATION=bearer(self.user))

    def make_notification(self, number: int) -> Notification:
        return Notification.objects.create(user=self.user, title=f"Notice {number}")

    def test_notification_list_does_not_grow_with_rows(self) -> None:
        self.assert_constant_queries("/api/v1/users/notifications/", self.make_notification)
