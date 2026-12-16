import django_filters
from django.utils.translation import gettext_lazy as _

from apps.abstracts.filters import CampusFilterSet
from apps.users.models import Notification, StudentProfile, User


class UserFilterSet(CampusFilterSet):
    """Filters for /users/ (admin): ?role=tutor&is_active=true&joined_from=2026-09-01"""

    joined_from = django_filters.DateFilter(
        field_name="created_at",
        lookup_expr="date__gte",
        label=_("Joined on or after (YYYY-MM-DD)"),
    )
    joined_to = django_filters.DateFilter(
        field_name="created_at",
        lookup_expr="date__lte",
        label=_("Joined on or before (YYYY-MM-DD)"),
    )

    class Meta:
        model = User
        fields = ("role", "preferred_language", "is_email_verified", "is_active")


class StudentProfileFilterSet(CampusFilterSet):
    """Filters for /users/student-profiles/: ?faculty=SITE&year_of_study=3"""

    class Meta:
        model = StudentProfile
        fields = ("faculty", "year_of_study")


class NotificationFilterSet(CampusFilterSet):
    """Filters for /users/notifications/: ?unread=true&kind=events"""

    unread = django_filters.BooleanFilter(
        field_name="read_at",
        lookup_expr="isnull",
        label=_("true: only unread, false: only read"),
    )

    class Meta:
        model = Notification
        fields = ("kind",)
