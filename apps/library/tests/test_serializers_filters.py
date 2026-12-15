"""Read / write serializers and FilterSets of the library API (card E2-04)."""

from datetime import datetime, timezone

from django.urls import reverse
from rest_framework import status

from apps.library.models import Bookmark, Resource
from apps.tutoring.models import Subject

from .helpers import LibraryAPITestCase, make_file, remove_temp_media


def tearDownModule() -> None:
    remove_temp_media()


LIST_URL = "library_api:resource-list"
LIST_FIELDS = {
    "id",
    "title",
    "resource_type",
    "subject",
    "subject_name",
    "uploader_name",
    "file_name",
    "download_count",
    "is_bookmarked",
    "created_at",
}
DETAIL_FIELDS = LIST_FIELDS | {
    "description",
    "uploader",
    "file_size",
    "page_count",
    "updated_at",
}


def detail_url(resource: Resource) -> str:
    return reverse("library_api:resource-detail", kwargs={"pk": resource.pk})


class ResourceSerializerTests(LibraryAPITestCase):
    """List, detail, create and update use different serializers."""

    def test_list_rows_are_short(self) -> None:
        self.client.force_authenticate(user=self.student)

        response = self.client.get(reverse(LIST_URL))

        self.assertEqual(set(response.data["results"][0]), LIST_FIELDS)

    def test_detail_has_every_field_but_never_the_file(self) -> None:
        self.client.force_authenticate(user=self.student)

        response = self.client.get(detail_url(self.resource))

        self.assertEqual(set(response.data), DETAIL_FIELDS)
        # storage may add a suffix (graphs_ab12cd.pdf) when the name is taken
        self.assertTrue(response.data["file_name"].startswith("graphs"))
        self.assertTrue(response.data["file_name"].endswith(".pdf"))
        self.assertNotIn("file", response.data)

    def test_upload_answers_with_the_detail_shape(self) -> None:
        self.client.force_authenticate(user=self.tutor)

        response = self.client.post(reverse(LIST_URL), self.upload_payload(), format="multipart")

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(set(response.data), DETAIL_FIELDS)
        self.assertEqual(response.data["uploader_name"], self.tutor.full_name)
        self.assertFalse(response.data["is_bookmarked"])

    def test_uploader_in_the_body_is_ignored(self) -> None:
        self.client.force_authenticate(user=self.tutor)
        payload = {**self.upload_payload(), "uploader": self.other_tutor.pk}

        response = self.client.post(reverse(LIST_URL), payload, format="multipart")

        self.assertEqual(response.data["uploader"], self.tutor.pk)

    def test_upload_needs_a_file(self) -> None:
        self.client.force_authenticate(user=self.tutor)
        payload = self.upload_payload()
        del payload["file"]

        response = self.client.post(reverse(LIST_URL), payload, format="multipart")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("file", response.data["errors"])

    def test_put_without_a_file_keeps_the_old_file(self) -> None:
        self.client.force_authenticate(user=self.tutor)
        old_file = self.resource.file.name
        payload = {
            "title": "Graph Theory, part 2",
            "description": "Lecture 2",
            "resource_type": Resource.ResourceType.LECTURE_NOTES,
            "subject": self.subject.pk,
        }

        response = self.client.put(detail_url(self.resource), payload, format="multipart")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(set(response.data), DETAIL_FIELDS)
        self.resource.refresh_from_db()
        self.assertEqual(self.resource.title, "Graph Theory, part 2")
        self.assertEqual(self.resource.file.name, old_file)


class ResourceFilterTests(LibraryAPITestCase):
    """ResourceFilterSet: subject, type, uploader, upload dates, ordering."""

    def setUp(self) -> None:
        super().setUp()
        self.client.force_authenticate(user=self.student)
        self.physics = Subject.objects.create(name="Physics")
        self.old_book = Resource.objects.create(
            title="Mechanics Textbook",
            file=make_file("mechanics.pdf"),
            resource_type=Resource.ResourceType.TEXTBOOK,
            subject=self.physics,
            uploader=self.other_tutor,
            download_count=50,
        )
        Resource.objects.filter(pk=self.old_book.pk).update(
            created_at=datetime(2026, 1, 10, 12, 0, tzinfo=timezone.utc)
        )

    def titles(self, params: dict[str, object], url: str = LIST_URL) -> list[str]:
        response = self.client.get(reverse(url), params)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        return [row["title"] for row in response.data["results"]]

    def test_filter_by_subject_and_type(self) -> None:
        self.assertEqual(self.titles({"subject": self.physics.pk}), ["Mechanics Textbook"])
        self.assertEqual(self.titles({"type": "lecture_notes"}), ["Graph Theory Notes"])

    def test_filter_by_uploader(self) -> None:
        self.assertEqual(self.titles({"uploader": self.other_tutor.pk}), ["Mechanics Textbook"])
        self.assertEqual(self.titles({"uploader": self.tutor.pk}), ["Graph Theory Notes"])

    def test_filter_by_upload_dates(self) -> None:
        self.assertEqual(self.titles({"uploaded_to": "2026-01-10"}), ["Mechanics Textbook"])
        self.assertEqual(self.titles({"uploaded_from": "2026-01-11"}), ["Graph Theory Notes"])
        self.assertEqual(
            self.titles({"uploaded_from": "2026-01-01", "uploaded_to": "2026-01-31"}),
            ["Mechanics Textbook"],
        )

    def test_order_by_downloads(self) -> None:
        self.assertEqual(
            self.titles({"ordering": "-download_count"}),
            ["Mechanics Textbook", "Graph Theory Notes"],
        )
        self.assertEqual(
            self.titles({"ordering": "download_count"}),
            ["Graph Theory Notes", "Mechanics Textbook"],
        )

    def test_default_order_is_newest_first(self) -> None:
        self.assertEqual(self.titles({}), ["Graph Theory Notes", "Mechanics Textbook"])

    def test_unknown_type_is_a_400(self) -> None:
        response = self.client.get(reverse(LIST_URL), {"type": "video"})

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_bad_date_is_a_400(self) -> None:
        response = self.client.get(reverse(LIST_URL), {"uploaded_from": "yesterday"})

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_my_uploads_takes_the_same_filters(self) -> None:
        self.client.force_authenticate(user=self.other_tutor)
        url = "library_api:resource-my-uploads"

        self.assertEqual(self.titles({"type": "textbook"}, url), ["Mechanics Textbook"])
        self.assertEqual(self.titles({"type": "presentation"}, url), [])


class BookmarkFilterTests(LibraryAPITestCase):
    def test_filter_bookmarks_by_type_and_subject(self) -> None:
        physics = Subject.objects.create(name="Physics")
        book = Resource.objects.create(
            title="Optics Textbook",
            file=make_file("optics.pdf"),
            resource_type=Resource.ResourceType.TEXTBOOK,
            subject=physics,
            uploader=self.tutor,
        )
        Bookmark.objects.create(user=self.student, resource=self.resource)
        Bookmark.objects.create(user=self.student, resource=book)
        self.client.force_authenticate(user=self.student)
        url = reverse("library_api:bookmark-list")

        by_type = self.client.get(url, {"type": "textbook"}).data["results"]
        by_subject = self.client.get(url, {"subject": self.subject.pk}).data["results"]

        self.assertEqual([row["resource"] for row in by_type], [book.pk])
        self.assertEqual([row["resource"] for row in by_subject], [self.resource.pk])
        self.assertEqual(set(by_type[0]["resource_detail"]), LIST_FIELDS)


class SubjectSerializerFilterTests(LibraryAPITestCase):
    def setUp(self) -> None:
        super().setUp()
        Subject.objects.create(name="Calculus", description="Limits and series")

    def test_list_rows_are_id_and_name(self) -> None:
        self.client.force_authenticate(user=self.student)

        response = self.client.get(reverse("library_api:subject-list"))

        self.assertEqual(set(response.data["results"][0]), {"id", "name"})

    def test_search_by_name_skips_the_cache(self) -> None:
        self.client.force_authenticate(user=self.student)
        url = reverse("library_api:subject-list")
        self.client.get(url)  # fills the cache with the full list

        response = self.client.get(url, {"q": "calc"})

        self.assertEqual([row["name"] for row in response.data["results"]], ["Calculus"])

    def test_create_answers_with_the_detail_shape(self) -> None:
        self.client.force_authenticate(user=self.admin)

        response = self.client.post(
            reverse("library_api:subject-list"), {"name": "Databases", "description": "SQL"}
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(
            set(response.data), {"id", "name", "description", "created_at", "updated_at"}
        )
