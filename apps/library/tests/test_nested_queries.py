"""Nested subject / uploader, bookmarks_count, is_bookmarked and query budgets (E3-07)."""

from django.urls import reverse
from rest_framework import status

from apps.abstracts.testing import QueryBudgetMixin
from apps.library.models import Bookmark, Resource
from apps.tutoring.models import Subject
from apps.users.models import User

from .helpers import LibraryAPITestCase, make_file, make_user, remove_temp_media


def tearDownModule() -> None:
    remove_temp_media()


def detail_url(resource: Resource) -> str:
    return reverse("library_api:resource-detail", kwargs={"pk": resource.pk})


class NestedFieldTests(LibraryAPITestCase):
    """subject and uploader are objects; the counts come from annotations."""

    def test_list_nests_subject_and_uploader(self) -> None:
        self.client.force_authenticate(user=self.student)

        row = self.client.get(reverse("library_api:resource-list")).data["results"][0]

        self.assertEqual(row["subject"], {"id": self.subject.pk, "name": "Algorithms"})
        self.assertEqual(
            row["uploader"],
            {"id": self.tutor.pk, "full_name": self.tutor.full_name, "role": User.Role.TUTOR},
        )

    def test_uploader_has_no_email(self) -> None:
        self.client.force_authenticate(user=self.student)

        response = self.client.get(detail_url(self.resource))

        self.assertNotIn("email", response.data["uploader"])

    def test_bookmarks_count_skips_deleted_bookmarks(self) -> None:
        Bookmark.objects.create(user=self.student, resource=self.resource)
        Bookmark.objects.create(user=self.other_tutor, resource=self.resource)
        Bookmark.objects.create(user=self.admin, resource=self.resource).soft_delete()
        self.client.force_authenticate(user=self.student)

        detail = self.client.get(detail_url(self.resource)).data
        row = self.client.get(reverse("library_api:resource-list")).data["results"][0]

        self.assertEqual(detail["bookmarks_count"], 2)
        self.assertEqual(row["bookmarks_count"], 2)

    def test_is_bookmarked_is_per_user(self) -> None:
        Bookmark.objects.create(user=self.student, resource=self.resource)

        self.client.force_authenticate(user=self.student)
        mine = self.client.get(detail_url(self.resource)).data
        self.client.force_authenticate(user=self.other_tutor)
        theirs = self.client.get(detail_url(self.resource)).data

        self.assertTrue(mine["is_bookmarked"])
        self.assertFalse(theirs["is_bookmarked"])

    def test_bookmark_action_answers_with_the_new_count(self) -> None:
        self.client.force_authenticate(user=self.student)
        url = reverse("library_api:resource-bookmark", args=[self.resource.pk])

        response = self.client.post(url)

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["resource_detail"]["bookmarks_count"], 1)
        self.assertTrue(response.data["resource_detail"]["is_bookmarked"])

    def test_bookmark_list_nests_counts_too(self) -> None:
        Bookmark.objects.create(user=self.student, resource=self.resource)
        Bookmark.objects.create(user=self.other_tutor, resource=self.resource)
        self.client.force_authenticate(user=self.student)

        row = self.client.get(reverse("library_api:bookmark-list")).data["results"][0]

        self.assertEqual(row["resource_detail"]["bookmarks_count"], 2)
        self.assertEqual(row["resource_detail"]["subject"]["name"], "Algorithms")

    def test_order_by_bookmarks_count(self) -> None:
        popular = Resource.objects.create(
            title="Popular Notes",
            file=make_file("popular.pdf"),
            resource_type=Resource.ResourceType.STUDY_GUIDE,
            subject=self.subject,
            uploader=self.tutor,
        )
        Bookmark.objects.create(user=self.student, resource=popular)
        Bookmark.objects.create(user=self.other_tutor, resource=popular)
        self.client.force_authenticate(user=self.student)

        response = self.client.get(
            reverse("library_api:resource-list"), {"ordering": "-bookmarks_count"}
        )

        titles = [row["title"] for row in response.data["results"]]
        self.assertEqual(titles, ["Popular Notes", "Graph Theory Notes"])


class LibraryQueryBudgetTests(QueryBudgetMixin, LibraryAPITestCase):
    """Every library list and detail costs the same queries for 1 row and for 21."""

    def setUp(self) -> None:
        super().setUp()
        self.client.force_authenticate(user=self.student)

    def make_resource(self, number: int) -> Resource:
        # a new subject and uploader per row: a missing select_related would show
        uploader = make_user(f"uploader{number}@kbtu.kz", User.Role.TUTOR)
        resource = Resource.objects.create(
            title=f"Notes {number}",
            file=make_file(f"notes_{number}.pdf"),
            resource_type=Resource.ResourceType.LECTURE_NOTES,
            subject=Subject.objects.create(name=f"Subject {number}"),
            uploader=uploader,
        )
        Bookmark.objects.create(user=uploader, resource=resource)
        Bookmark.objects.create(user=self.student, resource=resource)
        return resource

    def test_resource_list(self) -> None:
        self.assert_constant_queries(reverse("library_api:resource-list"), self.make_resource)

    def test_resource_list_filtered_and_ordered(self) -> None:
        url = reverse("library_api:resource-list") + "?type=lecture_notes&ordering=-bookmarks_count"

        self.assert_constant_queries(url, self.make_resource)

    def test_my_uploads(self) -> None:
        def make_own_resource(number: int) -> Resource:
            resource = self.make_resource(number)
            Resource.objects.filter(pk=resource.pk).update(uploader=self.tutor)
            return resource

        self.client.force_authenticate(user=self.tutor)

        self.assert_constant_queries(
            reverse("library_api:resource-my-uploads"), make_own_resource
        )

    def test_resource_detail_with_many_bookmarks(self) -> None:
        def make_bookmark(number: int) -> Bookmark:
            user = make_user(f"reader{number}@kbtu.kz")
            return Bookmark.objects.create(user=user, resource=self.resource)

        self.assert_constant_queries(detail_url(self.resource), make_bookmark)

    def test_bookmark_list(self) -> None:
        def make_bookmark(number: int) -> Bookmark:
            return Bookmark.objects.get(user=self.student, resource=self.make_resource(number))

        self.assert_constant_queries(reverse("library_api:bookmark-list"), make_bookmark)

    def test_subject_list(self) -> None:
        def make_subject(number: int) -> Subject:
            return Subject.objects.create(name=f"Course {number}")

        self.assert_constant_queries(reverse("library_api:subject-list"), make_subject)
