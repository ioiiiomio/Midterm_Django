import django_filters
from django.utils.translation import gettext_lazy as _

from apps.abstracts.filters import CampusFilterSet
from apps.tutoring.models import Subject

from .models import Bookmark, Resource


class ResourceFilterSet(CampusFilterSet):
    """Filters for /library/resources/ (and /my-uploads/)."""

    q = django_filters.CharFilter(
        field_name="title",
        lookup_expr="icontains",
        label=_("Search by title"),
    )
    subject = django_filters.NumberFilter(
        field_name="subject_id",
        label=_("Subject ID"),
    )
    type = django_filters.ChoiceFilter(
        field_name="resource_type",
        choices=Resource.ResourceType.choices,
        label=_("Resource type"),
    )
    uploader = django_filters.NumberFilter(
        field_name="uploader_id",
        label=_("Uploader ID"),
    )
    uploaded_from = django_filters.DateFilter(
        field_name="created_at",
        lookup_expr="date__gte",
        label=_("Uploaded on or after (YYYY-MM-DD)"),
    )
    uploaded_to = django_filters.DateFilter(
        field_name="created_at",
        lookup_expr="date__lte",
        label=_("Uploaded on or before (YYYY-MM-DD)"),
    )

    class Meta:
        model = Resource
        fields = ()  # every filter is declared above


class BookmarkFilterSet(CampusFilterSet):
    """Filters for /library/bookmarks/: ?subject=3  ?type=textbook"""

    subject = django_filters.NumberFilter(
        field_name="resource__subject_id",
        label=_("Subject ID"),
    )
    type = django_filters.ChoiceFilter(
        field_name="resource__resource_type",
        choices=Resource.ResourceType.choices,
        label=_("Resource type"),
    )

    class Meta:
        model = Bookmark
        fields = ()


class SubjectFilterSet(CampusFilterSet):
    """Filters for /library/subjects/: ?q=calc"""

    q = django_filters.CharFilter(
        field_name="name",
        lookup_expr="icontains",
        label=_("Search by name"),
    )

    class Meta:
        model = Subject
        fields = ()
