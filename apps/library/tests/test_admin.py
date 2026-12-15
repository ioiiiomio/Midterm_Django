"""Admin panel review (card E1-04)."""

from django.urls import reverse

from apps.abstracts.testing import QueryBudgetMixin
from apps.library.models import Bookmark, Resource

from .helpers import LibraryTestCase, make_file, remove_temp_media


def tearDownModule() -> None:
    remove_temp_media()


class ResourceAdminTests(QueryBudgetMixin, LibraryTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.admin.is_staff = self.admin.is_superuser = True
        self.admin.save()
        self.client.force_login(self.admin)

    def make_resource(self, number: int) -> Resource:
        resource = Resource.objects.create(
            title=f"Sheet {number}",
            file=make_file(f"sheet_{number}.pdf"),
            resource_type=Resource.ResourceType.STUDY_GUIDE,
            subject=self.subject,
            uploader=self.owner,
        )
        Bookmark.objects.create(user=self.other, resource=resource)
        return resource

    def test_resource_list_query_count_is_flat(self) -> None:
        self.assert_constant_queries(
            reverse("admin:library_resource_changelist"), self.make_resource
        )

    def test_list_shows_bookmarks_count(self) -> None:
        Bookmark.objects.create(user=self.other, resource=self.resource)

        response = self.client.get(reverse("admin:library_resource_changelist"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "column-bookmarks_count")

    def test_change_page_has_bookmark_inline(self) -> None:
        Bookmark.objects.create(user=self.other, resource=self.resource)

        response = self.client.get(
            reverse("admin:library_resource_change", args=[self.resource.pk])
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "bookmarks-TOTAL_FORMS")

    def test_soft_delete_and_restore_actions(self) -> None:
        url = reverse("admin:library_resource_changelist")
        selected = {"_selected_action": [self.resource.pk]}

        self.client.post(url, {"action": "soft_delete_selected", **selected})
        self.resource.refresh_from_db()
        self.assertIsNotNone(self.resource.deleted_at)

        self.client.post(url, {"action": "restore_selected", **selected})
        self.resource.refresh_from_db()
        self.assertIsNone(self.resource.deleted_at)


class BookmarkAdminActionTests(LibraryTestCase):
    def test_soft_delete_action_on_bookmarks(self) -> None:
        self.admin.is_staff = self.admin.is_superuser = True
        self.admin.save()
        self.client.force_login(self.admin)
        bookmark = Bookmark.objects.create(user=self.other, resource=self.resource)

        self.client.post(
            reverse("admin:library_bookmark_changelist"),
            {"action": "soft_delete_selected", "_selected_action": [bookmark.pk]},
        )

        bookmark.refresh_from_db()
        self.assertIsNotNone(bookmark.deleted_at)
