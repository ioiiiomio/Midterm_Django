from datetime import timedelta

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import OperationalError, connection, transaction
from django.db.models import Exists, F, OuterRef, Q, QuerySet
from django.db.models.functions import Greatest
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.translation import gettext as _
from drf_spectacular.utils import extend_schema
from rest_framework import mixins
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.viewsets import GenericViewSet

from apps.abstracts.cache import get_or_set
from apps.abstracts.permissions import is_admin
from apps.abstracts.querysets import count_related
from apps.abstracts.ratelimit import rate_limit
from apps.abstracts.viewsets import SoftDeleteModelViewSet

from .cache import list_key
from .filters import EventFilterSet, RegistrationFilterSet, WaitlistFilterSet
from .models import Event, EventRegistration, EventWaitlistEntry
from .permissions import IsOrganizerOrAdmin, IsRegistrantOrOrganizer
from .serializers import (
    EventCreateSerializer,
    EventDetailSerializer,
    EventListSerializer,
    EventUpdateSerializer,
    RegistrationSerializer,
    WaitlistSerializer,
)
from .services import cancel_registration, lock_event, register_student


def active_registrations() -> QuerySet[EventRegistration]:
    """Not cancelled, the event isn't deleted; event and student in the same query."""
    return EventRegistration.objects.active().filter(
        event__deleted_at__isnull=True
    ).select_related("event", "student")


class EventViewSet(SoftDeleteModelViewSet):
    """Campus events: everyone reads and registers, the organizer manages."""

    queryset = Event.objects.select_related("organizer", "club")
    serializer_classes = {
        "list": EventListSerializer,
        "upcoming": EventListSerializer,
        "organized": EventListSerializer,
        "retrieve": EventDetailSerializer,
        "create": EventCreateSerializer,
        "update": EventUpdateSerializer,
        "partial_update": EventUpdateSerializer,
    }
    serializer_class = EventDetailSerializer
    permission_classes = (IsOrganizerOrAdmin,)
    filterset_class = EventFilterSet
    search_fields = ("title", "description", "location")
    ordering_fields = ("date", "title", "capacity", "registrations_count", "created_at")

    LIST_ACTIONS = ("list", "upcoming", "organized")

    def get_queryset(self) -> QuerySet[Event]:
        # counts are subqueries in the same SELECT: no query per event
        queryset = (
            super()
            .get_queryset()
            .annotate(
                registrations_count=count_related(EventRegistration.objects.active(), "event")
            )
            .annotate(spots_left=Greatest(F("capacity") - F("registrations_count"), 0))
        )
        if self.action in self.LIST_ACTIONS:
            return queryset
        return queryset.annotate(
            waitlist_count=count_related(EventWaitlistEntry.objects.active(), "event"),
            is_registered=Exists(
                EventRegistration.objects.active().filter(
                    event=OuterRef("pk"), student=self.request.user.pk
                )
            ),
        )

    def list(self, request: Request, *args: object, **kwargs: object) -> Response:
        """Cached for 60 s per URL and language, cleared when an event, a
        registration or the waitlist changes."""

        def produce() -> dict[str, object]:
            return super(EventViewSet, self).list(request, *args, **kwargs).data

        return Response(get_or_set(list_key(request), produce, 60))

    @rate_limit(scope="user", rate="10/m")
    def create(self, request: Request, *args: object, **kwargs: object) -> Response:
        return super().create(request, *args, **kwargs)

    def perform_create(self, serializer: EventCreateSerializer) -> None:
        serializer.save(organizer=self.request.user)

    @rate_limit(scope="user", rate="10/m")
    @transaction.atomic
    def update(self, request: Request, *args: object, **kwargs: object) -> Response:
        lock_event(kwargs["pk"])
        return super().update(request, *args, **kwargs)

    @transaction.atomic
    def destroy(self, request: Request, *args: object, **kwargs: object) -> Response:
        lock_event(kwargs["pk"])
        return super().destroy(request, *args, **kwargs)

    def require_student(self) -> None:
        if self.request.user.role != "student":
            raise PermissionDenied(_("Only students may register for events."))

    @extend_schema(request=None, responses={201: RegistrationSerializer})
    @action(detail=True, methods=["post"])
    @rate_limit(scope="user", rate="5/m")
    def register(self, request: Request, pk: str | None = None) -> Response:
        try:
            self.get_object()
            self.require_student()
            registration = register_student(pk, request.user.pk)
        except DjangoValidationError as error:
            # Same envelope as apps/abstracts/exceptions.py, plus a real boolean
            # telling the client it can call join_waitlist instead.
            return Response(
                {
                    "detail": error.messages[0],
                    "code": "invalid",
                    "waitlist_available": self.get_object().spots_left == 0,
                },
                status=400,
            )
        except OperationalError as error:
            if connection.vendor != "sqlite" or "locked" not in str(error).lower():
                raise
            raise ValidationError(_("Registration is busy. Please try again.")) from error
        return Response(RegistrationSerializer(registration).data, status=201)

    @extend_schema(request=None, responses={204: None})
    @action(detail=True, methods=["post"])
    @rate_limit(scope="user", rate="5/m")
    def cancel_registration(self, request: Request, pk: str | None = None) -> Response:
        self.get_object()
        cancel_registration(pk, request.user.pk)
        return Response(status=204)

    @extend_schema(request=None, responses={201: WaitlistSerializer})
    @action(detail=True, methods=["post"])
    @transaction.atomic
    @rate_limit(scope="user", rate="5/m")
    def join_waitlist(self, request: Request, pk: str | None = None) -> Response:
        self.get_object()
        self.require_student()
        event = lock_event(pk)
        if event.has_started or event.available_spots:
            raise ValidationError(_("Waitlist requires a full upcoming event."))
        if event.registrations.active().filter(student=request.user).exists():
            raise ValidationError(_("You are already registered for this event."))
        entry = event.waitlist.filter(student=request.user).first()
        if entry and entry.deleted_at is None:
            raise ValidationError(_("You are already on the waitlist."))
        if entry:
            entry.position = EventWaitlistEntry.next_position(event)
            entry.deleted_at = None
            entry.save()
        else:
            entry = event.waitlist.create(
                student=request.user, position=EventWaitlistEntry.next_position(event)
            )
        return Response(WaitlistSerializer(entry).data, status=201)

    @extend_schema(responses=RegistrationSerializer(many=True), filters=False)
    @action(detail=True, pagination_class=None)
    def participants(self, request: Request, pk: str | None = None) -> Response:
        event = self.get_object()
        rows = event.registrations.active().select_related("event", "student")
        return Response(RegistrationSerializer(rows, many=True).data)

    @action(detail=False)
    def upcoming(self, request: Request) -> Response:
        now = timezone.now()
        qs = self.get_queryset().filter(date__gt=now, date__lte=now + timedelta(days=7))
        return self.event_page(qs)

    def event_page(self, qs: QuerySet[Event]) -> Response:
        page = self.paginate_queryset(self.filter_queryset(qs))
        return self.get_paginated_response(self.get_serializer(page, many=True).data)

    @action(detail=False)
    def organized(self, request: Request) -> Response:
        return self.event_page(self.get_queryset().filter(organizer=request.user))

    @extend_schema(responses=RegistrationSerializer(many=True), filters=False)
    @action(detail=False, pagination_class=None)
    def my_registrations(self, request: Request) -> Response:
        qs = active_registrations().filter(student=request.user)
        return Response(RegistrationSerializer(qs, many=True).data)


class EventRegistrationViewSet(
    mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.DestroyModelMixin, GenericViewSet
):
    """Registrations: your own, and those of the events you organize."""

    queryset = EventRegistration.objects.none()
    serializer_class = RegistrationSerializer
    permission_classes = (IsRegistrantOrOrganizer,)
    filterset_class = RegistrationFilterSet
    search_fields = ("event__title", "student__email", "student__first_name", "student__last_name")
    ordering_fields = ("registered_at", "event__date")

    def get_queryset(self) -> QuerySet[EventRegistration]:
        qs = active_registrations()
        user = self.request.user
        if not user.is_authenticated:
            return qs.none()
        return qs if is_admin(user) else qs.filter(Q(student=user) | Q(event__organizer=user))

    def perform_destroy(self, instance: EventRegistration) -> None:
        cancel_registration(instance.event_id, instance.student_id)

    @extend_schema(request=None, responses=RegistrationSerializer)
    @action(detail=True, methods=["post"])
    @transaction.atomic
    def check_in(self, request: Request, pk: str | None = None) -> Response:
        registration = self.get_object()
        event = lock_event(registration.event_id)
        # Re-read after acquiring the event lock: cancellation may have won the race.
        registration = get_object_or_404(
            # of=self: lock the registration, not the joined event and student
            self.get_queryset().select_for_update(of=("self",)),
            pk=registration.pk,
        )
        self.check_object_permissions(request, registration)
        if not event.has_started:
            raise ValidationError(_("Check-in is available only after the event starts."))
        registration.attended = True
        registration.save(update_fields=["attended", "updated_at"])
        return Response(self.get_serializer(registration).data)


class EventWaitlistViewSet(mixins.ListModelMixin, mixins.DestroyModelMixin, GenericViewSet):
    """Your own places in the queues for full events."""

    queryset = EventWaitlistEntry.objects.none()
    serializer_class = WaitlistSerializer
    permission_classes = (IsRegistrantOrOrganizer,)
    filterset_class = WaitlistFilterSet
    search_fields = ("event__title",)
    ordering_fields = ("position", "event__date", "created_at")

    def get_queryset(self) -> QuerySet[EventWaitlistEntry]:
        if not self.request.user.is_authenticated:
            return self.queryset
        return (
            EventWaitlistEntry.objects.active()
            .filter(student=self.request.user, event__deleted_at__isnull=True)
            .select_related("event", "student")
        )

    @transaction.atomic
    def perform_destroy(self, instance: EventWaitlistEntry) -> None:
        lock_event(instance.event_id)
        instance.soft_delete()
