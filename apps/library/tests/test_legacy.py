"""Old HTML views (kept frozen next to the API, like tutoring's legacy views)."""

from django.urls import reverse

from apps.library.models import Resource
from apps.tutoring.models import Subject

from .helpers import LibraryTestCase, make_file, remove_temp_media


def tearDownModule() -> None:
    remove_temp_media()


class ListViewTests(LibraryTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.force_login(self.other)

    def test_list_requires_login(self) -> None:
        self.client.logout()
        response = self.client.get(reverse("library:list"))
        self.assertEqual(response.status_code, 302)

    def test_upload_link_only_for_uploaders(self) -> None:
        upload_url = reverse("library:resource_create")
        self.assertNotContains(self.client.get(reverse("library:list")), upload_url)
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(reverse("library:list")), upload_url)

    def test_list_page_opens(self) -> None:
        response = self.client.get(reverse("library:list"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Matrix notes")

    def test_search_by_title(self) -> None:
        url = reverse("library:list")
        found = self.client.get(url, {"q": "matrix"})
        missing = self.client.get(url, {"q": "chemistry"})
        self.assertContains(found, "Matrix notes")
        self.assertNotContains(missing, "Matrix notes")

    def test_filter_by_subject(self) -> None:
        other_subject = Subject.objects.create(name="Physics")
        url = reverse("library:list")
        response = self.client.get(url, {"subject": other_subject.pk})
        self.assertNotContains(response, "Matrix notes")

    def test_filter_by_type(self) -> None:
        url = reverse("library:list")
        response = self.client.get(url, {"type": "textbook"})
        self.assertNotContains(response, "Matrix notes")

    def test_deleted_resource_is_hidden(self) -> None:
        self.resource.soft_delete()
        response = self.client.get(reverse("library:list"))
        self.assertNotContains(response, "Matrix notes")


class CreateViewTests(LibraryTestCase):
    def test_create_requires_login(self) -> None:
        response = self.client.get(reverse("library:resource_create"))
        self.assertEqual(response.status_code, 302)

    def test_create_valid_resource(self) -> None:
        self.client.force_login(self.owner)
        response = self.client.post(reverse("library:resource_create"), self.form_data())
        self.assertEqual(response.status_code, 302)
        new = Resource.objects.get(title="New resource")
        self.assertEqual(new.uploader, self.owner)

    def test_student_cannot_upload(self) -> None:
        self.client.force_login(self.other)
        response = self.client.post(reverse("library:resource_create"), self.form_data())
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Resource.objects.filter(title="New resource").exists())

    def test_admin_can_upload(self) -> None:
        self.client.force_login(self.admin)
        response = self.client.post(reverse("library:resource_create"), self.form_data())
        self.assertEqual(response.status_code, 302)

    def test_create_rejects_bad_file_type(self) -> None:
        self.client.force_login(self.owner)
        data = self.form_data(file=make_file("virus.exe"))
        response = self.client.post(reverse("library:resource_create"), data)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Resource.objects.filter(title="New resource").exists())


class PermissionTests(LibraryTestCase):
    def test_owner_can_edit(self) -> None:
        self.client.force_login(self.owner)
        url = reverse("library:resource_update", args=[self.resource.pk])
        response = self.client.post(url, self.form_data(title="Changed"))
        self.assertEqual(response.status_code, 302)
        self.resource.refresh_from_db()
        self.assertEqual(self.resource.title, "Changed")

    def test_other_user_cannot_edit(self) -> None:
        self.client.force_login(self.other)
        url = reverse("library:resource_update", args=[self.resource.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 403)

    def test_other_user_cannot_delete(self) -> None:
        self.client.force_login(self.other)
        url = reverse("library:resource_delete", args=[self.resource.pk])
        response = self.client.post(url)
        self.assertEqual(response.status_code, 403)
        self.resource.refresh_from_db()
        self.assertIsNone(self.resource.deleted_at)

    def test_admin_can_edit_any_resource(self) -> None:
        self.client.force_login(self.admin)
        url = reverse("library:resource_update", args=[self.resource.pk])
        response = self.client.post(url, self.form_data(title="Fixed by admin"))
        self.assertEqual(response.status_code, 302)
        self.resource.refresh_from_db()
        self.assertEqual(self.resource.title, "Fixed by admin")

    def test_admin_can_delete_any_resource(self) -> None:
        self.client.force_login(self.admin)
        url = reverse("library:resource_delete", args=[self.resource.pk])
        self.client.post(url)
        self.resource.refresh_from_db()
        self.assertIsNotNone(self.resource.deleted_at)

    def test_owner_can_delete(self) -> None:
        self.client.force_login(self.owner)
        url = reverse("library:resource_delete", args=[self.resource.pk])
        response = self.client.post(url)
        self.assertEqual(response.status_code, 302)
        self.resource.refresh_from_db()
        self.assertIsNotNone(self.resource.deleted_at)


class DownloadTests(LibraryTestCase):
    def test_download_requires_login(self) -> None:
        url = reverse("library:resource_download", args=[self.resource.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 302)

    def test_logged_in_user_can_download(self) -> None:
        self.client.force_login(self.other)
        url = reverse("library:resource_download", args=[self.resource.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        content = b"".join(response.streaming_content)
        self.assertEqual(content, b"some file content")
