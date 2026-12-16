"""Library REST API: CRUD, role rules, downloads, bookmarks, subjects."""

from django.urls import reverse
from rest_framework import status

from apps.library.models import Bookmark, Resource
from apps.tutoring.models import Subject

from .helpers import LibraryAPITestCase, make_file, remove_temp_media


def tearDownModule() -> None:
    remove_temp_media()


LIST_URL = "library_api:resource-list"


def detail_url(resource: Resource) -> str:
    return reverse("library_api:resource-detail", kwargs={"pk": resource.pk})


class ResourceListTests(LibraryAPITestCase):
    """Ported from the old HTML list page tests."""

    def titles(self, params: dict[str, object] | None = None) -> list[str]:
        response = self.client.get(reverse(LIST_URL), params or {})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        return [item["title"] for item in response.data["results"]]

    def test_list_requires_login(self) -> None:
        response = self.client.get(reverse(LIST_URL))
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_list_shows_resources(self) -> None:
        self.client.force_authenticate(user=self.student)
        self.assertEqual(self.titles(), ["Graph Theory Notes"])

    def test_search_by_title(self) -> None:
        self.client.force_authenticate(user=self.student)
        self.assertEqual(self.titles({"q": "graph"}), ["Graph Theory Notes"])
        self.assertEqual(self.titles({"q": "chemistry"}), [])

    def test_filter_by_subject(self) -> None:
        self.client.force_authenticate(user=self.student)
        other_subject = Subject.objects.create(name="Physics")
        self.assertEqual(self.titles({"subject": other_subject.pk}), [])
        self.assertEqual(self.titles({"subject": self.subject.pk}), ["Graph Theory Notes"])

    def test_filter_by_type(self) -> None:
        self.client.force_authenticate(user=self.student)
        self.assertEqual(self.titles({"type": Resource.ResourceType.TEXTBOOK}), [])

    def test_deleted_resource_is_hidden(self) -> None:
        self.client.force_authenticate(user=self.student)
        self.resource.soft_delete()
        self.assertEqual(self.titles(), [])
        response = self.client.get(detail_url(self.resource))
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)


class UploadTests(LibraryAPITestCase):
    """Who may upload, and which files are accepted."""

    def test_upload_requires_login(self) -> None:
        response = self.client.post(reverse(LIST_URL), self.upload_payload(), format="multipart")
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_student_cannot_upload(self) -> None:
        self.client.force_authenticate(user=self.student)
        response = self.client.post(reverse(LIST_URL), self.upload_payload(), format="multipart")
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertFalse(Resource.objects.filter(title="Dynamic Programming").exists())

    def test_tutor_can_upload_and_becomes_uploader(self) -> None:
        self.client.force_authenticate(user=self.tutor)
        response = self.client.post(reverse(LIST_URL), self.upload_payload(), format="multipart")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["uploader"]["id"], self.tutor.pk)
        self.assertNotIn("file", response.data)  # no public file link

    def test_admin_can_upload(self) -> None:
        self.client.force_authenticate(user=self.admin)
        response = self.client.post(reverse(LIST_URL), self.upload_payload(), format="multipart")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

    def test_bad_file_type_rejected(self) -> None:
        self.client.force_authenticate(user=self.tutor)
        payload = self.upload_payload(make_file("script.exe"))
        response = self.client.post(reverse(LIST_URL), payload, format="multipart")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("file", response.data["errors"])

    def test_deleted_subject_rejected(self) -> None:
        self.client.force_authenticate(user=self.tutor)
        self.subject.soft_delete()
        response = self.client.post(reverse(LIST_URL), self.upload_payload(), format="multipart")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("subject", response.data["errors"])


class EditDeleteTests(LibraryAPITestCase):
    """Only the uploader or an admin may change a resource."""

    def test_uploader_can_edit(self) -> None:
        self.client.force_authenticate(user=self.tutor)
        response = self.client.patch(detail_url(self.resource), {"title": "Changed"})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.resource.refresh_from_db()
        self.assertEqual(self.resource.title, "Changed")

    def test_other_tutor_cannot_edit(self) -> None:
        self.client.force_authenticate(user=self.other_tutor)
        response = self.client.patch(detail_url(self.resource), {"title": "Hacked"})
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_student_cannot_edit(self) -> None:
        self.client.force_authenticate(user=self.student)
        response = self.client.patch(detail_url(self.resource), {"title": "Hacked"})
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_admin_can_edit_any_resource(self) -> None:
        self.client.force_authenticate(user=self.admin)
        response = self.client.patch(detail_url(self.resource), {"title": "Fixed by admin"})
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_uploader_can_delete(self) -> None:
        self.client.force_authenticate(user=self.tutor)
        response = self.client.delete(detail_url(self.resource))
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.resource.refresh_from_db()
        self.assertIsNotNone(self.resource.deleted_at)  # soft delete, the row stays

    def test_other_tutor_cannot_delete(self) -> None:
        self.client.force_authenticate(user=self.other_tutor)
        response = self.client.delete(detail_url(self.resource))
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.resource.refresh_from_db()
        self.assertIsNone(self.resource.deleted_at)

    def test_admin_can_delete_any_resource(self) -> None:
        self.client.force_authenticate(user=self.admin)
        response = self.client.delete(detail_url(self.resource))
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)


class DownloadTests(LibraryAPITestCase):
    def test_download_requires_login(self) -> None:
        url = reverse("library_api:resource-download", kwargs={"pk": self.resource.pk})
        self.assertEqual(self.client.get(url).status_code, status.HTTP_401_UNAUTHORIZED)

    def test_logged_in_user_can_download(self) -> None:
        self.client.force_authenticate(user=self.student)
        url = reverse("library_api:resource-download", kwargs={"pk": self.resource.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(b"".join(response.streaming_content), b"some file content")


class BookmarkTests(LibraryAPITestCase):
    def bookmark_url(self, name: str) -> str:
        return reverse(f"library_api:resource-{name}", kwargs={"pk": self.resource.pk})

    def test_bookmark_and_unbookmark(self) -> None:
        self.client.force_authenticate(user=self.student)
        response = self.client.post(self.bookmark_url("bookmark"))
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(Bookmark.objects.active().count(), 1)

        response = self.client.post(self.bookmark_url("unbookmark"))
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertEqual(Bookmark.objects.active().count(), 0)

    def test_bookmark_twice_keeps_one(self) -> None:
        self.client.force_authenticate(user=self.student)
        self.client.post(self.bookmark_url("bookmark"))
        response = self.client.post(self.bookmark_url("bookmark"))
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(Bookmark.objects.active().count(), 1)

    def test_bookmark_again_after_unbookmark(self) -> None:
        self.client.force_authenticate(user=self.student)
        self.client.post(self.bookmark_url("bookmark"))
        self.client.post(self.bookmark_url("unbookmark"))
        response = self.client.post(self.bookmark_url("bookmark"))
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(Bookmark.objects.active().count(), 1)

    def test_unbookmark_without_bookmark(self) -> None:
        self.client.force_authenticate(user=self.student)
        response = self.client.post(self.bookmark_url("unbookmark"))
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_users_see_only_their_own_bookmarks(self) -> None:
        Bookmark.objects.create(user=self.student, resource=self.resource)
        self.client.force_authenticate(user=self.other_tutor)
        response = self.client.get(reverse("library_api:bookmark-list"))
        self.assertEqual(response.data["count"], 0)

    def test_cannot_delete_someone_elses_bookmark(self) -> None:
        bookmark = Bookmark.objects.create(user=self.student, resource=self.resource)
        self.client.force_authenticate(user=self.other_tutor)
        url = reverse("library_api:bookmark-detail", kwargs={"pk": bookmark.pk})
        response = self.client.delete(url)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        bookmark.refresh_from_db()
        self.assertIsNone(bookmark.deleted_at)

    def test_bookmarks_of_deleted_resources_are_hidden(self) -> None:
        Bookmark.objects.create(user=self.student, resource=self.resource)
        self.resource.soft_delete()
        self.client.force_authenticate(user=self.student)
        response = self.client.get(reverse("library_api:bookmark-list"))
        self.assertEqual(response.data["count"], 0)


class MyUploadsAndSubjectsTests(LibraryAPITestCase):
    def test_my_uploads_shows_only_own_resources(self) -> None:
        self.client.force_authenticate(user=self.other_tutor)
        response = self.client.get(reverse("library_api:resource-my-uploads"))
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 0)

        self.client.force_authenticate(user=self.tutor)
        response = self.client.get(reverse("library_api:resource-my-uploads"))
        self.assertEqual(response.data["count"], 1)

    def test_subject_writes_admin_only(self) -> None:
        url = reverse("library_api:subject-list")
        self.client.force_authenticate(user=self.tutor)
        response = self.client.post(url, {"name": "Calculus"})
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(user=self.admin)
        response = self.client.post(url, {"name": "Calculus"})
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
