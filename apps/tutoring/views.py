from django.db import transaction
from django.db.models import Avg, Count, Prefetch, Q, QuerySet
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, status
from rest_framework.decorators import action
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.serializers import BaseSerializer
from rest_framework.viewsets import GenericViewSet

from apps.abstracts.ratelimit import rate_limit
from apps.abstracts.viewsets import ReadWriteSerializerMixin, SoftDeleteModelViewSet
from apps.tutoring.cache import (
    TUTOR_DIRECTORY_TTL,
    TUTOR_RATING_TTL,
    cached_value,
    directory_key,
    rating_key,
)
from apps.tutoring.filters import (
    BookingFilterSet,
    ReviewFilterSet,
    SessionFilterSet,
    TutorFilterSet,
)
from apps.tutoring.models import Booking, Review, Subject, TutoringSession, TutorProfile
from apps.tutoring.permissions import IsBookingStudent, IsReviewAuthor, IsTutorOwner
from apps.tutoring.serializers import (
    BookingCreateSerializer,
    BookingDetailSerializer,
    BookingListSerializer,
    BookingStudentSerializer,
    EmptySerializer,
    ReviewCreateSerializer,
    ReviewDetailSerializer,
    ReviewListSerializer,
    ReviewUpdateSerializer,
    SessionCreateSerializer,
    SessionDetailSerializer,
    SessionListSerializer,
    SessionUpdateSerializer,
    TutorProfileCreateSerializer,
    TutorProfileDetailSerializer,
    TutorProfileListSerializer,
    TutorProfileUpdateSerializer,
    TutorStatsSerializer,
)
from apps.tutoring.services import (
    book_session,
    cancel_booking,
    cancel_session,
    visible_sessions,
    with_seats,
)
from apps.users.models import User


def tutor_profiles_with_stats(queryset: QuerySet) -> QuerySet:
    review_filter = Q(
        sessions__deleted_at__isnull=True,
        sessions__is_cancelled=False,
        sessions__bookings__deleted_at__isnull=True,
        sessions__bookings__status=Booking.Status.CONFIRMED,
        sessions__bookings__review__deleted_at__isnull=True,
    )
    return (
        queryset.filter(user__in=User.objects.active().filter(is_active=True))
        .select_related("user")
        .prefetch_related(Prefetch("subjects", queryset=Subject.objects.active()))
        .annotate(
            average_rating=Avg("sessions__bookings__review__rating", filter=review_filter),
            reviews_count=Count(
                "sessions__bookings__review",
                filter=review_filter,
                distinct=True,
            ),
            sessions_taught=Count(
                "sessions",
                filter=Q(
                    sessions__deleted_at__isnull=True,
                    sessions__is_cancelled=False,
                    sessions__ends_at__lte=timezone.now(),
                ),
                distinct=True,
            ),
        )
    )


class TutorProfileViewSet(SoftDeleteModelViewSet):
    """Tutor directory; only a profile's tutor can create, change or delete it."""

    queryset = TutorProfile.objects.all()
    serializer_class = TutorProfileDetailSerializer
    serializer_classes = {
        "list": TutorProfileListSerializer,
        "retrieve": TutorProfileDetailSerializer,
        "create": TutorProfileCreateSerializer,
        "update": TutorProfileUpdateSerializer,
        "partial_update": TutorProfileUpdateSerializer,
    }
    permission_classes = (IsTutorOwner,)
    filterset_class = TutorFilterSet
    search_fields = ("headline", "bio", "user__first_name", "user__last_name")
    ordering_fields = ("hourly_rate", "created_at", "average_rating")
    ordering = ("user__first_name", "user__last_name", "pk")

    def get_serializer_class(self) -> type[BaseSerializer]:
        if self.action == "me":
            if self.request.method == "PATCH":
                return TutorProfileUpdateSerializer
            return TutorProfileDetailSerializer
        return super().get_serializer_class()

    def get_queryset(self) -> QuerySet:
        if getattr(self, "swagger_fake_view", False):
            return self.queryset.none()
        queryset = tutor_profiles_with_stats(super().get_queryset())
        if self.action != "list" and self.request.user.is_authenticated:
            queryset = queryset.filter(Q(is_available=True) | Q(user=self.request.user))
        return queryset

    @extend_schema(
        parameters=[
            OpenApiParameter("subject", int),
            OpenApiParameter("q", str),
            OpenApiParameter("is_available", bool),
            OpenApiParameter("min_rating", float),
        ]
    )
    def list(self, request: Request, *args: object, **kwargs: object) -> Response:
        """Cache the directory page using the complete URL and query string."""
        key = directory_key(request.build_absolute_uri(request.path), request.query_params)
        payload = cached_value(
            key,
            lambda: super(TutorProfileViewSet, self).list(request, *args, **kwargs).data,
            TUTOR_DIRECTORY_TTL,
        )
        return Response(payload)

    @transaction.atomic
    def perform_create(self, serializer: TutorProfileCreateSerializer) -> None:
        User.objects.select_for_update().get(pk=self.request.user.pk)
        serializer.save(user=self.request.user)

    @transaction.atomic
    def perform_destroy(self, instance: TutorProfile) -> None:
        for session in instance.sessions.active().filter(starts_at__gt=timezone.now()):
            cancel_session(session.pk)
        super().perform_destroy(instance)

    @action(detail=False, methods=["get", "patch"])
    def me(self, request: Request) -> Response:
        profile = get_object_or_404(self.get_queryset(), user=request.user)
        self.check_object_permissions(request, profile)
        if request.method == "PATCH":
            serializer = self.get_serializer(profile, data=request.data, partial=True)
            serializer.is_valid(raise_exception=True)
            serializer.save()
            return self.read_response(serializer.instance)
        return Response(self.get_serializer(profile).data)

    @extend_schema(responses=ReviewListSerializer(many=True))
    @action(detail=True, methods=["get"])
    def reviews(self, request: Request, pk: int | None = None) -> Response:
        tutor = self.get_object()
        queryset = ReviewViewSet.get_tutoring_reviews().filter(
            booking__session__tutor=tutor,
        )
        return self._page(queryset, ReviewListSerializer)

    @extend_schema(responses=SessionListSerializer(many=True))
    @action(detail=True, methods=["get"])
    def available_sessions(self, request: Request, pk: int | None = None) -> Response:
        tutor = self.get_object()
        queryset = with_seats(
            visible_sessions()
            .filter(
                tutor=tutor,
                tutor__is_available=True,
                is_cancelled=False,
                starts_at__gt=timezone.now(),
            )
            .select_related("subject")
            .prefetch_related(
                Prefetch(
                    "tutor",
                    queryset=tutor_profiles_with_stats(TutorProfile.objects.active()),
                )
            ),
            request.user,
        )
        return self._page(
            queryset.filter(spots_left__gt=0).order_by("starts_at", "pk"),
            SessionListSerializer,
        )

    @extend_schema(responses=TutorStatsSerializer)
    @action(detail=True, methods=["get"])
    def stats(self, request: Request, pk: int | None = None) -> Response:
        tutor = self.get_object()
        average_rating = cached_value(
            rating_key(tutor.pk),
            lambda: tutor.average_rating,
            TUTOR_RATING_TTL,
        )
        result = {
            "average_rating": average_rating,
            "review_count": tutor.reviews_count,
            "sessions_taught": tutor.sessions_taught,
        }
        return Response(TutorStatsSerializer(result).data)

    def _page(
        self,
        queryset: QuerySet,
        serializer_class: type[BaseSerializer],
    ) -> Response:
        page = self.paginate_queryset(queryset)
        serializer = serializer_class(
            page if page is not None else queryset,
            many=True,
            context=self.get_serializer_context(),
        )
        return (
            self.get_paginated_response(serializer.data)
            if page is not None
            else Response(serializer.data)
        )


class TutoringSessionViewSet(SoftDeleteModelViewSet):
    """Browse sessions; tutors manage their own schedule and students book seats."""

    queryset = TutoringSession.objects.all()
    serializer_class = SessionDetailSerializer
    serializer_classes = {
        "list": SessionListSerializer,
        "retrieve": SessionDetailSerializer,
        "create": SessionCreateSerializer,
        "update": SessionUpdateSerializer,
        "partial_update": SessionUpdateSerializer,
        "my_schedule": SessionListSerializer,
    }
    permission_classes = (IsTutorOwner,)
    filterset_class = SessionFilterSet
    search_fields = ("title", "description", "tutor__user__first_name", "subject__name")
    ordering_fields = ("starts_at", "ends_at", "created_at")
    ordering = ("starts_at", "pk")

    def get_permissions(self) -> list[BasePermission]:
        if self.action == "book":
            return [IsBookingStudent()]
        return super().get_permissions()

    def get_queryset(self) -> QuerySet:
        if getattr(self, "swagger_fake_view", False):
            return self.queryset.none()
        queryset = (
            super()
            .get_queryset()
            .filter(pk__in=visible_sessions())
            .select_related("subject")
            .prefetch_related(
                Prefetch(
                    "tutor",
                    queryset=tutor_profiles_with_stats(TutorProfile.objects.active()),
                )
            )
        )
        queryset = with_seats(queryset, self.request.user)
        if self.action == "my_schedule":
            return queryset.filter(tutor__user=self.request.user)
        return queryset

    @transaction.atomic
    def perform_create(self, serializer: SessionCreateSerializer) -> None:
        tutor = get_object_or_404(
            TutorProfile.objects.active().select_for_update(),
            user=self.request.user,
        )
        serializer.save(tutor=tutor)

    @transaction.atomic
    def perform_update(self, serializer: SessionUpdateSerializer) -> None:
        TutorProfile.objects.select_for_update().get(pk=serializer.instance.tutor_id)
        serializer.instance = TutoringSession.objects.select_for_update().get(
            pk=serializer.instance.pk,
        )
        serializer.save()

    def perform_destroy(self, instance: TutoringSession) -> None:
        cancel_session(instance.pk, delete=True)

    @extend_schema(request=EmptySerializer, responses={201: BookingDetailSerializer})
    @action(detail=True, methods=["post"])
    @rate_limit("user", "5/m", bucket="tutoring-book")
    def book(self, request: Request, pk: int | None = None) -> Response:
        session = self.get_object()
        booking = book_session(request.user, session.pk)
        return Response(
            BookingDetailSerializer(
                BookingViewSet.get_booking_queryset(request.user).get(pk=booking.pk),
                context=self.get_serializer_context(),
            ).data,
            status=status.HTTP_201_CREATED,
        )

    @extend_schema(request=EmptySerializer, responses=SessionDetailSerializer)
    @action(detail=True, methods=["post"])
    def cancel(self, request: Request, pk: int | None = None) -> Response:
        session = cancel_session(self.get_object().pk)
        return self.read_response(session)

    @extend_schema(responses=BookingStudentSerializer(many=True))
    @action(detail=True, methods=["get"])
    def students(self, request: Request, pk: int | None = None) -> Response:
        session = self.get_object()
        queryset = (
            session.bookings.active()
            .filter(
                status=Booking.Status.CONFIRMED,
                student__in=User.objects.active(),
            )
            .select_related("student")
        )
        page = self.paginate_queryset(queryset)
        data = BookingStudentSerializer(
            page if page is not None else queryset,
            many=True,
            context=self.get_serializer_context(),
        ).data
        return self.get_paginated_response(data) if page is not None else Response(data)

    @action(detail=False, methods=["get"])
    def my_schedule(self, request: Request) -> Response:
        return self.list(request)


class BookingViewSet(
    ReadWriteSerializerMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    GenericViewSet,
):
    queryset = Booking.objects.all()
    serializer_class = BookingDetailSerializer
    serializer_classes = {
        "list": BookingListSerializer,
        "retrieve": BookingDetailSerializer,
        "create": BookingCreateSerializer,
        "my_bookings": BookingListSerializer,
    }
    permission_classes = (IsBookingStudent,)
    filterset_class = BookingFilterSet
    search_fields = ("session__title", "session__subject__name")
    ordering_fields = ("created_at", "session__starts_at")
    ordering = ("session__starts_at", "pk")

    @staticmethod
    def get_booking_queryset(user: User) -> QuerySet:
        sessions = with_seats(visible_sessions().select_related("subject"), user).prefetch_related(
            Prefetch(
                "tutor",
                queryset=tutor_profiles_with_stats(TutorProfile.objects.active()),
            )
        )
        return (
            Booking.objects.active()
            .filter(session__in=visible_sessions())
            .select_related("student")
            .prefetch_related(Prefetch("session", queryset=sessions))
        )

    def get_queryset(self) -> QuerySet:
        if getattr(self, "swagger_fake_view", False):
            return self.queryset.none()
        return self.get_booking_queryset(self.request.user).filter(student=self.request.user)

    def perform_create(self, serializer: BookingCreateSerializer) -> None:
        serializer.save(student=self.request.user)

    @rate_limit("user", "5/m", bucket="tutoring-book")
    def create(self, request: Request, *args: object, **kwargs: object) -> Response:
        return super().create(request, *args, **kwargs)

    @extend_schema(request=EmptySerializer, responses=BookingDetailSerializer)
    @action(detail=True, methods=["post"])
    @rate_limit("user", "5/m")
    def cancel(self, request: Request, pk: int | None = None) -> Response:
        booking = cancel_booking(self.get_object().pk)
        return self.read_response(booking)

    @action(detail=False, methods=["get"])
    def my_bookings(self, request: Request) -> Response:
        return self.list(request)


class ReviewViewSet(SoftDeleteModelViewSet):
    queryset = Review.objects.all()
    serializer_class = ReviewDetailSerializer
    serializer_classes = {
        "list": ReviewListSerializer,
        "retrieve": ReviewDetailSerializer,
        "create": ReviewCreateSerializer,
        "update": ReviewUpdateSerializer,
        "partial_update": ReviewUpdateSerializer,
    }
    permission_classes = (IsReviewAuthor,)
    filterset_class = ReviewFilterSet
    search_fields = (
        "comment",
        "booking__session__title",
        "booking__session__tutor__user__first_name",
    )
    ordering_fields = ("created_at", "rating")
    ordering = ("-created_at", "-pk")

    @staticmethod
    def get_tutoring_reviews() -> QuerySet:
        return (
            Review.objects.active()
            .filter(
                booking__in=Booking.objects.active().filter(
                    session__in=visible_sessions(),
                    student__in=User.objects.active().filter(is_active=True),
                )
            )
            .select_related(
                "booking__student",
                "booking__session__tutor__user",
                "booking__session__subject",
            )
        )

    def get_queryset(self) -> QuerySet:
        if getattr(self, "swagger_fake_view", False):
            return self.queryset.none()
        return self.get_tutoring_reviews()

    @rate_limit("user", "3/m")
    def create(self, request: Request, *args: object, **kwargs: object) -> Response:
        return super().create(request, *args, **kwargs)
