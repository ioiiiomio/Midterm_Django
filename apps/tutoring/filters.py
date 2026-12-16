from django.db.models import Q, QuerySet
from django_filters import rest_framework as filters

from apps.tutoring.models import Booking, Review, Subject, TutoringSession, TutorProfile


class TutorFilterSet(filters.FilterSet):
    subject = filters.CharFilter(method="filter_subject")
    q = filters.CharFilter(method="filter_query")
    is_available = filters.BooleanFilter(method="filter_availability")
    min_rating = filters.NumberFilter(field_name="average_rating", lookup_expr="gte")

    class Meta:
        model = TutorProfile
        fields = ("subject", "q", "is_available", "min_rating")

    def filter_subject(self, queryset: QuerySet, name: str, value: str) -> QuerySet:
        if not value.isdecimal():
            return queryset.none()
        return queryset.filter(subjects__pk=value, subjects__deleted_at__isnull=True)

    def filter_query(self, queryset: QuerySet, name: str, value: str) -> QuerySet:
        return queryset.filter(
            Q(headline__icontains=value)
            | Q(bio__icontains=value)
            | Q(user__first_name__icontains=value)
            | Q(user__last_name__icontains=value)
        )

    def filter_availability(
        self,
        queryset: QuerySet,
        name: str,
        value: bool,
    ) -> QuerySet:
        return queryset.filter(is_available=value)

    def filter_queryset(self, queryset: QuerySet) -> QuerySet:
        queryset = super().filter_queryset(queryset)
        if "is_available" not in self.data:
            queryset = queryset.filter(is_available=True)
        return queryset


class SessionFilterSet(filters.FilterSet):
    subject = filters.ModelChoiceFilter(queryset=Subject.objects.active())
    starts_from = filters.IsoDateTimeFilter(field_name="starts_at", lookup_expr="gte")
    starts_to = filters.IsoDateTimeFilter(field_name="starts_at", lookup_expr="lte")
    has_spots = filters.BooleanFilter(method="filter_has_spots")

    class Meta:
        model = TutoringSession
        fields = ("subject", "starts_from", "starts_to", "has_spots")

    def filter_has_spots(
        self,
        queryset: QuerySet,
        name: str,
        value: bool,
    ) -> QuerySet:
        if value:
            return queryset.filter(spots_left__gt=0)
        return queryset.filter(spots_left__lte=0)


class BookingFilterSet(filters.FilterSet):
    status = filters.ChoiceFilter(choices=Booking.Status.choices)
    subject = filters.ModelChoiceFilter(
        field_name="session__subject",
        queryset=Subject.objects.active(),
    )
    starts_from = filters.IsoDateTimeFilter(field_name="session__starts_at", lookup_expr="gte")
    starts_to = filters.IsoDateTimeFilter(field_name="session__starts_at", lookup_expr="lte")

    class Meta:
        model = Booking
        fields = ("status", "subject", "starts_from", "starts_to")


class ReviewFilterSet(filters.FilterSet):
    tutor = filters.ModelChoiceFilter(
        field_name="booking__session__tutor",
        queryset=TutorProfile.objects.active(),
    )
    rating = filters.NumberFilter()
    created_from = filters.IsoDateTimeFilter(field_name="created_at", lookup_expr="gte")
    created_to = filters.IsoDateTimeFilter(field_name="created_at", lookup_expr="lte")

    class Meta:
        model = Review
        fields = ("tutor", "rating", "created_from", "created_to")
