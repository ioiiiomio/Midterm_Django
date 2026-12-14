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

    def test_helper_catches_an_n_plus_one(self) -> None:
        # the library bookmark list has a known N+1 (fix L1, card E0-10),
        # so it shows the helper failing; when L1 is fixed this test moves there
        from apps.library.models import Bookmark, Resource
        from apps.tutoring.models import Subject

        subject = Subject.objects.create(name="Algebra")

        def make_bookmark(number: int) -> Bookmark:
            resource = Resource.objects.create(
                title=f"Notes {number}",
                subject=subject,
                uploader=self.user,
                file=f"resources/notes_{number}.pdf",
            )
            return Bookmark.objects.create(user=self.user, resource=resource)

        with self.assertRaises(AssertionError):
            self.assert_constant_queries("/api/v1/library/bookmarks/", make_bookmark, extra_rows=3)
