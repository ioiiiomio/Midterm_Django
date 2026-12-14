import django_filters


class CampusFilterSet(django_filters.FilterSet):
    """Base FilterSet for every app: adds ?created_after= / ?created_before=.

        class EventFilterSet(CampusFilterSet):
            class Meta:
                model = Event
                fields = ("category", "organizer", "club")

    Put it in apps/<app>/filters.py and set `filterset_class` on the ViewSet.
    """

    created_after = django_filters.IsoDateTimeFilter(field_name="created_at", lookup_expr="gte")
    created_before = django_filters.IsoDateTimeFilter(field_name="created_at", lookup_expr="lte")
