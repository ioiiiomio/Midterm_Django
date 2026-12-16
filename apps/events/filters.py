import django_filters
from django.db.models import QuerySet
from django.utils.translation import gettext_lazy as _

from apps.abstracts.filters import CampusFilterSet

from .models import Event, EventRegistration, EventWaitlistEntry


DATE_ERRORS = {"invalid": _("Enter a valid date.")}


class EventFilterSet(CampusFilterSet):
    """Filters for /events/events/, upcoming/ and organized/:
    ?category=campus&date_from=2026-12-17&has_spots=true"""

    date = django_filters.DateFilter(
        field_name="date",
        lookup_expr="date",
        label=_("On this day (YYYY-MM-DD)"),
        error_messages=DATE_ERRORS,
    )
    date_from = django_filters.DateFilter(
        field_name="date",
        lookup_expr="date__gte",
        label=_("On this day or later (YYYY-MM-DD)"),
        error_messages=DATE_ERRORS,
    )
    date_to = django_filters.DateFilter(
        field_name="date",
        lookup_expr="date__lte",
        label=_("On this day or earlier (YYYY-MM-DD)"),
        error_messages=DATE_ERRORS,
    )
    category = django_filters.ChoiceFilter(
        choices=Event.Category.choices,
        label=_("category"),
        error_messages={"invalid_choice": _("Select a valid event category.")},
    )
    organizer = django_filters.NumberFilter(field_name="organizer_id", label=_("Organizer ID"))
    club = django_filters.NumberFilter(field_name="club_id", label=_("Club ID"))
    has_spots = django_filters.BooleanFilter(
        method="filter_has_spots",
        label=_("true: only events with free seats, false: only full ones"),
    )

    class Meta:
        model = Event
        fields = ()  # every filter is declared above

    def filter_has_spots(
        self, queryset: QuerySet[Event], name: str, value: bool
    ) -> QuerySet[Event]:
        # spots_left is annotated in EventViewSet.get_queryset()
        return queryset.filter(spots_left__gt=0) if value else queryset.filter(spots_left=0)


class RegistrationFilterSet(CampusFilterSet):
    """Filters for /events/registrations/: ?event=3&attended=false"""

    event = django_filters.NumberFilter(field_name="event_id", label=_("Event ID"))

    class Meta:
        model = EventRegistration
        fields = ("attended",)


class WaitlistFilterSet(CampusFilterSet):
    """Filters for /events/waitlist/: ?event=3"""

    event = django_filters.NumberFilter(field_name="event_id", label=_("Event ID"))

    class Meta:
        model = EventWaitlistEntry
        fields = ()
