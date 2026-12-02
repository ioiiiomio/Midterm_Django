from django.db import transaction
from django.db.models import Avg, Count, F, Prefetch, Q, QuerySet
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, status
from rest_framework.decorators import action
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.viewsets import GenericViewSet

from apps.abstracts.ratelimit import rate_limit
from apps.abstracts.viewsets import SoftDeleteModelViewSet
from apps.tutoring.cache import RATING_TTL, TUTORS_TTL, cached, rating_key, tutors_key
from apps.tutoring.models import Booking, Review, Subject, TutoringSession, TutorProfile
from apps.tutoring.permissions import IsBookingStudent, IsReviewAuthor, IsTutorOwner
from apps.tutoring.serializers import (
    BookingSerializer,
    EmptySerializer,
    ReviewSerializer,
    TutoringSessionSerializer,
    TutorProfileSerializer,
    TutorStatsSerializer,
)
from apps.tutoring.services import (
    book_session,
    cancel_booking,
    cancel_session,
    visible_sessions,
)
from apps.users.models import User


class TutorProfileViewSet(SoftDeleteModelViewSet):
    """Tutor directory; only a profile's tutor can create, change or delete it."""

    queryset = TutorProfile.objects.all()
    serializer_class = TutorProfileSerializer
    permission_classes = (IsTutorOwner,)
    filter_backends = ()

    def get_queryset(self) -> QuerySet:
        if getattr(self, "swagger_fake_view", False):
            return self.queryset.none()
        queryset = (
            super()
            .get_queryset()
            .filter(
                user__in=User.objects.active().filter(is_active=True),
            )
            .select_related("user")
            .prefetch_related(
                Prefetch("subjects", queryset=Subject.objects.active()),
            )
        )
        if self.action == "list":
            queryset = queryset.filter(is_available=True)
            subject = self.request.query_params.get("subject", "")
            if subject:
                if not subject.isdigit():
                    return queryset.none()
                queryset = queryset.filter(
                    subjects__pk=subject, subjects__in=Subject.objects.active()
                )
            query = self.request.query_params.get("q", "").strip()
            if query:
                queryset = queryset.filter(
                    Q(headline__icontains=query)
                    | Q(bio__icontains=query)
                    | Q(user__first_name__icontains=query)
                    | Q(user__last_name__icontains=query),
                )
        elif self.request.user.is_authenticated:
            queryset = queryset.filter(Q(is_available=True) | Q(user=self.request.user))
        return queryset.distinct()

    @extend_schema(parameters=[OpenApiParameter("subject", int), OpenApiParameter("q", str)])
    def list(self, request: Request, *args: object, **kwargs: object) -> Response:
        # The directory is the same for every logged-in user, so one entry per filter set.
        def produce() -> object:
            return super(TutorProfileViewSet, self).list(request, *args, **kwargs).data

        return Response(cached(tutors_key(request), produce, TUTORS_TTL))

    @transaction.atomic
    def perform_create(self, serializer: TutorProfileSerializer) -> None:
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
        else:
            serializer = self.get_serializer(profile)
        return Response(serializer.data)

    @extend_schema(responses=ReviewSerializer(many=True))
    @action(detail=True, methods=["get"])
    def reviews(self, request: Request, pk: int | None = None) -> Response:
        tutor = self.get_object()
        queryset = ReviewViewSet.queryset.active().filter(booking__session__tutor=tutor)
        return self._page(queryset, ReviewSerializer)

    @extend_schema(responses=TutoringSessionSerializer(many=True))
    @action(detail=True, methods=["get"])
    def available_sessions(self, request: Request, pk: int | None = None) -> Response:
        tutor = self.get_object()
        queryset = (
            visible_sessions()
            .filter(
                tutor=tutor,
                tutor__is_available=True,
                is_cancelled=False,
                starts_at__gt=timezone.now(),
            )
            .annotate(
                seats_taken=Count(
                    "bookings",
                    filter=Q(
                        bookings__in=Booking.objects.active().filter(
                            status=Booking.Status.CONFIRMED
                        ),
                    ),
                ),
            )
        )
        return self._page(
            queryset.filter(seats_taken__lt=F("capacity")).order_by("starts_at", "pk"),
            TutoringSessionSerializer,
        )

    @extend_schema(responses=TutorStatsSerializer)
    @action(detail=True, methods=["get"])
    def stats(self, request: Request, pk: int | None = None) -> Response:
        tutor = self.get_object()

        def produce() -> dict[str, object]:
            reviews = ReviewViewSet.queryset.active().filter(booking__session__tutor=tutor)
            return reviews.aggregate(average_rating=Avg("rating"), review_count=Count("id"))

        # Copy: the sessions count below is live and must not end up in the cached value.
        result = dict(cached(rating_key(tutor.pk), produce, RATING_TTL))
        result["sessions_taught"] = (
            tutor.sessions.active()
            .filter(
                is_cancelled=False,
                ends_at__lte=timezone.now(),
            )
            .count()
        )
        return Response(TutorStatsSerializer(result).data)

    def _page(self, queryset: QuerySet, serializer_class: type) -> Response:
        page = self.paginate_queryset(queryset)
        serializer = serializer_class(
            page if page is not None else queryset,
            many=True,
            context=self.get_serializer_context(),
        )
        return (
            self.get_paginated_response(serializer.data)
            if page is not None
            else Response(
                serializer.data,
            )
        )


class TutoringSessionViewSet(SoftDeleteModelViewSet):
    """Browse sessions; tutors manage their own schedule and students book seats."""

    queryset = TutoringSession.objects.all()
    serializer_class = TutoringSessionSerializer
    permission_classes = (IsTutorOwner,)
    filter_backends = ()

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
            .select_related(
                "tutor__user",
                "subject",
            )
        )
        if self.action == "my_schedule":
            return queryset.filter(tutor__user=self.request.user)
        return queryset

    @transaction.atomic
    def perform_create(self, serializer: TutoringSessionSerializer) -> None:
        tutor = get_object_or_404(
            TutorProfile.objects.active().select_for_update(),
            user=self.request.user,
        )
        serializer.save(tutor=tutor)

    @transaction.atomic
    def perform_update(self, serializer: TutoringSessionSerializer) -> None:
        TutorProfile.objects.select_for_update().get(pk=serializer.instance.tutor_id)
        serializer.instance = TutoringSession.objects.select_for_update().get(
            pk=serializer.instance.pk,
        )
        serializer.save()

    def perform_destroy(self, instance: TutoringSession) -> None:
        cancel_session(instance.pk, delete=True)

    @extend_schema(request=EmptySerializer, responses={201: BookingSerializer})
    @action(detail=True, methods=["post"])
    @rate_limit(scope="user", rate="5/m")  # every call locks the student and the session row
    def book(self, request: Request, pk: int | None = None) -> Response:
        session = self.get_object()
        booking = book_session(request.user, session.pk)
        return Response(BookingSerializer(booking).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=EmptySerializer, responses=TutoringSessionSerializer)
    @action(detail=True, methods=["post"])
    def cancel(self, request: Request, pk: int | None = None) -> Response:
        session = cancel_session(self.get_object().pk)
        return Response(self.get_serializer(session).data)

    @extend_schema(responses=BookingSerializer(many=True))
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
        data = BookingSerializer(page if page is not None else queryset, many=True).data
        return self.get_paginated_response(data) if page is not None else Response(data)

    @action(detail=False, methods=["get"])
    def my_schedule(self, request: Request) -> Response:
        return self.list(request)


class BookingViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    GenericViewSet,
):
    queryset = Booking.objects.all()
    serializer_class = BookingSerializer
    permission_classes = (IsBookingStudent,)
    filter_backends = ()

    def get_queryset(self) -> QuerySet:
        if getattr(self, "swagger_fake_view", False):
            return self.queryset.none()
        return (
            self.queryset.active()
            .filter(
                student=self.request.user,
                session__in=visible_sessions(),
            )
            .select_related("session__tutor__user", "session__subject")
        )

    # Same service and the same row locks as TutoringSessionViewSet.book, so the same limit.
    @rate_limit(scope="user", rate="5/m")
    def create(self, request: Request, *args: object, **kwargs: object) -> Response:
        return super().create(request, *args, **kwargs)

    def perform_create(self, serializer: BookingSerializer) -> None:
        serializer.save(student=self.request.user)

    @extend_schema(request=EmptySerializer, responses=BookingSerializer)
    @action(detail=True, methods=["post"])
    @rate_limit(scope="user", rate="5/m")  # every call locks the student and the session row
    def cancel(self, request: Request, pk: int | None = None) -> Response:
        booking = cancel_booking(self.get_object().pk)
        return Response(self.get_serializer(booking).data)

    @action(detail=False, methods=["get"])
    def my_bookings(self, request: Request) -> Response:
        return self.list(request)


class ReviewViewSet(SoftDeleteModelViewSet):
    queryset = Review.objects.filter(
        booking__in=Booking.objects.active().filter(
            session__in=visible_sessions(),
            student__in=User.objects.active(),
        ),
    ).select_related("booking__student", "booking__session__tutor")
    serializer_class = ReviewSerializer
    permission_classes = (IsReviewAuthor,)
    filter_backends = ()

    # A review needs a finished session, so a student writes few; 3/m stops comment spam.
    @rate_limit(scope="user", rate="3/m")
    def create(self, request: Request, *args: object, **kwargs: object) -> Response:
        return super().create(request, *args, **kwargs)
