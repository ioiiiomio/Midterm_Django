"""Fixes L1 and L3-L5 from the final code review (card E0-10)."""

from pathlib import Path

from django.conf import settings
from django.test import TestCase
from django.urls import reverse
from rest_framework import status

from apps.abstracts.testing import FrozenRateLimitClockMixin, QueryBudgetMixin
from apps.library.models import Bookmark, Resource
from apps.library.tests.helpers import (
    LibraryAPITestCase,
    make_file,
    make_user,
    remove_temp_media,
)
from apps.users.models import User


def tearDownModule() -> None:
    remove_temp_media()


class BookmarkListQueryTests(QueryBudgetMixin, LibraryAPITestCase):
    def make_bookmark(self, number: int) -> Bookmark:
        resource = Resource.objects.create(
            title=f"Notes {number}",
            file=make_file(f"notes_{number}.pdf"),
            resource_type=Resource.ResourceType.LECTURE_NOTES,
            subject=self.subject,
            uploader=self.tutor,
        )
        return Bookmark.objects.create(user=self.student, resource=resource)

    def test_bookmark_list_query_count_is_flat(self) -> None:  # L1
        self.client.force_authenticate(user=self.student)

        self.assert_constant_queries(reverse("library_api:bookmark-list"), self.make_bookmark)

    def test_bookmarked_resources_say_so(self) -> None:
        self.client.force_authenticate(user=self.student)
        self.make_bookmark(1)

        response = self.client.get(reverse("library_api:bookmark-list"))

        self.assertTrue(response.data["results"][0]["resource_detail"]["is_bookmarked"])


class BookmarkRateLimitTests(FrozenRateLimitClockMixin, LibraryAPITestCase):
    def test_twenty_first_bookmark_call_in_a_minute_is_429(self) -> None:  # L3
        self.client.force_authenticate(user=self.student)
        url = reverse("library_api:resource-bookmark", args=[self.resource.pk])

        for _ in range(20):
            self.assertNotEqual(self.client.post(url).status_code, 429)
        response = self.client.post(url)

        self.assertEqual(response.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertIn("Retry-After", response)


class BookmarkAdminTests(QueryBudgetMixin, TestCase):  # L4
    def test_bookmark_admin_list_query_count_is_flat(self) -> None:
        from apps.tutoring.models import Subject

        admin = make_user("root@kbtu.kz", User.Role.ADMIN)
        admin.is_staff = admin.is_superuser = True
        admin.save()
        self.client.force_login(admin)
        subject = Subject.objects.create(name="Physics")

        def make_bookmark(number: int) -> Bookmark:
            resource = Resource.objects.create(
                title=f"Sheet {number}", file=f"resources/s{number}.pdf", subject=subject,
                uploader=admin, resource_type=Resource.ResourceType.STUDY_GUIDE,
            )
            return Bookmark.objects.create(user=make_user(f"b{number}@kbtu.kz"), resource=resource)

        self.assert_constant_queries("/admin/library/bookmark/", make_bookmark)


class LayoutTests(TestCase):
    def test_library_has_all_three_catalogs(self) -> None:  # L5
        locale = Path(settings.BASE_DIR) / "apps" / "library" / "locale"
        for language in ("en", "ru", "kk"):
            self.assertTrue((locale / language / "LC_MESSAGES" / "django.mo").exists(), language)
