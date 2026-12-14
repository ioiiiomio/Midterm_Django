from django.test import TestCase
from rest_framework.test import APIClient

from apps.users.models import Notification
from apps.users.tests.helpers import bearer, make_user


URL = "/api/v1/users/notifications/"


class CampusPaginationTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.user = make_user()
        Notification.objects.bulk_create(
            Notification(user=cls.user, title=f"Notice {number}") for number in range(45)
        )

    def setUp(self) -> None:
        self.client = APIClient(HTTP_AUTHORIZATION=bearer(self.user))

    def test_default_page_has_twenty_rows_and_page_info(self) -> None:
        response = self.client.get(URL)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            set(response.data),
            {"count", "total_pages", "current_page", "page_size", "next", "previous", "results"},
        )
        self.assertEqual(response.data["count"], 45)
        self.assertEqual(response.data["total_pages"], 3)
        self.assertEqual(response.data["current_page"], 1)
        self.assertEqual(response.data["page_size"], 20)
        self.assertEqual(len(response.data["results"]), 20)
        self.assertIsNone(response.data["previous"])

    def test_client_picks_page_size(self) -> None:
        response = self.client.get(URL, {"page_size": 10, "page": 2})

        self.assertEqual(response.data["page_size"], 10)
        self.assertEqual(response.data["total_pages"], 5)
        self.assertEqual(response.data["current_page"], 2)
        self.assertEqual(len(response.data["results"]), 10)

    def test_page_size_is_capped_at_one_hundred(self) -> None:
        response = self.client.get(URL, {"page_size": 500})

        self.assertEqual(response.data["page_size"], 100)
        self.assertEqual(len(response.data["results"]), 45)
