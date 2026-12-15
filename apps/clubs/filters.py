import django_filters
from django.db.models import Q, QuerySet

from apps.abstracts.filters import CampusFilterSet
from apps.clubs.models import Club, ClubAnnouncement, Membership


class ClubFilterSet(CampusFilterSet):
    q = django_filters.CharFilter(method="filter_q")

    class Meta:
        model = Club
        fields = ("category", "president")

    def filter_q(self, queryset:QuerySet[Club], name: str, value: str) -> QuerySet[Club]:
        term = value.strip()
        if not term:
            return queryset
        return queryset.filter(Q(name__icontains=term) | Q(description__icontains=term))


class MembershipFilterSet(CampusFilterSet):

    class Meta:
        model = Membership
        fields = ("status","club","role")

class ClubAnnouncementFilterSet(CampusFilterSet):

    class Meta:
        model = ClubAnnouncement
        fields = ("club", "is_pinned")
