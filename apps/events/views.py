from datetime import timedelta
from typing import Any

from django.db import OperationalError, connection, transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.translation import gettext as _
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.viewsets import GenericViewSet

from apps.abstracts.cache import get_or_set
from apps.abstracts.ratelimit import rate_limit
from apps.abstracts.viewsets import SoftDeleteModelViewSet

from .cache import list_key
from .models import Event, EventRegistration, EventWaitlistEntry
from .permissions import IsOrganizerOrAdmin, IsRegistrantOrOrganizer, admin
from .serializers import EventSerializer, RegistrationSerializer, WaitlistSerializer
from .services import cancel_registration, lock_event, register_student


class EventViewSet(SoftDeleteModelViewSet):
    queryset = Event.objects.all()
    serializer_class = EventSerializer
    permission_classes = (IsOrganizerOrAdmin,)

    def get_queryset(self) -> Any:
        qs = super().get_queryset()
        if self.request.query_params.get("date"):
            from django.core.exceptions import ValidationError as DjangoValidationError
            from django.forms import DateField

            try:
                date = DateField().clean(self.request.query_params["date"])
            except DjangoValidationError as error:
                raise ValidationError({"date": _("Enter a valid date.")}) from error
            qs = qs.filter(date__date=date)
        if self.request.query_params.get("category"):
            category = self.request.query_params["category"]
            if category not in Event.Category.values:
                raise ValidationError({"category": _("Select a valid event category.")})
            qs = qs.filter(category=category)
        return qs

    @extend_schema(parameters=[OpenApiParameter("date", str), OpenApiParameter("category", str)])
    def list(self, request: Any, *args: Any, **kwargs: Any) -> Response:
        def produce() -> Any:
            return super(EventViewSet, self).list(request, *args, **kwargs).data

        return Response(get_or_set(list_key(request), produce, 60))

    @rate_limit(scope="user", rate="10/m")
    def create(self, request: Any, *args: Any, **kwargs: Any) -> Response:
        return super().create(request, *args, **kwargs)

    def perform_create(self, serializer: Any) -> Any:
        serializer.save(organizer=self.request.user)

    @rate_limit(scope="user", rate="10/m")
    @transaction.atomic
    def update(self, request: Any, *args: Any, **kwargs: Any) -> Any:
        lock_event(kwargs["pk"])
        return super().update(request, *args, **kwargs)

    @transaction.atomic
    def destroy(self, request: Any, *args: Any, **kwargs: Any) -> Any:
        lock_event(kwargs["pk"])
        return super().destroy(request, *args, **kwargs)

    def require_student(self) -> Any:
        if self.request.user.role != "student":
            raise PermissionDenied(_("Only students may register for events."))

    @action(detail=True, methods=["post"])
    @rate_limit(scope="user", rate="5/m")
    def register(self, request: Any, pk: Any = None) -> Any:
        from django.core.exceptions import ValidationError as DjangoValidationError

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
                    "waitlist_available": self.get_object().available_spots == 0,
                },
                status=400,
            )
        except OperationalError as error:
            if connection.vendor != "sqlite" or "locked" not in str(error).lower():
                raise
            raise ValidationError(_("Registration is busy. Please try again.")) from error
        return Response(RegistrationSerializer(registration).data, status=201)

    @action(detail=True, methods=["post"])
    @rate_limit(scope="user", rate="5/m")
    def cancel_registration(self, request: Any, pk: Any = None) -> Any:
        self.get_object()
        cancel_registration(pk, request.user.pk)
        return Response(status=204)

    @action(detail=True, methods=["post"])
    @transaction.atomic
    @rate_limit(scope="user", rate="5/m")
    def join_waitlist(self, request: Any, pk: Any = None) -> Any:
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

    @action(detail=True)
    def participants(self, request: Any, pk: Any = None) -> Any:
        event = self.get_object()
        return Response(RegistrationSerializer(event.registrations.active(), many=True).data)

    @action(detail=False)
    def upcoming(self, request: Any) -> Any:
        now = timezone.now()
        qs = self.get_queryset().filter(date__gt=now, date__lte=now + timedelta(days=7))
        return self.event_page(qs)

    def event_page(self, qs: Any) -> Any:
        page = self.paginate_queryset(qs)
        return self.get_paginated_response(self.get_serializer(page, many=True).data)

    @action(detail=False)
    def organized(self, request: Any) -> Any:
        return self.event_page(self.get_queryset().filter(organizer=request.user))

    @action(detail=False)
    def my_registrations(self, request: Any) -> Any:
        qs = EventRegistration.objects.active().filter(
            student=request.user, event__in=Event.objects.active()
        )
        return Response(RegistrationSerializer(qs, many=True).data)


class EventRegistrationViewSet(
    mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.DestroyModelMixin, GenericViewSet
):
    serializer_class = RegistrationSerializer
    permission_classes = (IsRegistrantOrOrganizer,)

    def get_queryset(self) -> Any:
        qs = EventRegistration.objects.active().filter(event__in=Event.objects.active())
        user = self.request.user
        if not user.is_authenticated:
            return qs.none()
        return qs if admin(user) else qs.filter(Q(student=user) | Q(event__organizer=user))

    def perform_destroy(self, instance: Any) -> Any:
        cancel_registration(instance.event_id, instance.student_id)

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def check_in(self, request: Any, pk: Any = None) -> Any:
        registration = self.get_object()
        event = lock_event(registration.event_id)
        # Re-read after acquiring the event lock: cancellation may have won the race.
        registration = get_object_or_404(
            self.get_queryset().select_for_update(), pk=registration.pk
        )
        self.check_object_permissions(request, registration)
        if not event.has_started:
            raise ValidationError(_("Check-in is available only after the event starts."))
        registration.attended = True
        registration.save(update_fields=["attended", "updated_at"])
        return Response(self.get_serializer(registration).data)


class EventWaitlistViewSet(mixins.ListModelMixin, mixins.DestroyModelMixin, GenericViewSet):
    queryset = EventWaitlistEntry.objects.none()
    serializer_class = WaitlistSerializer
    permission_classes = (IsRegistrantOrOrganizer,)

    def get_queryset(self) -> Any:
        if not self.request.user.is_authenticated:
            return self.queryset
        return EventWaitlistEntry.objects.active().filter(
            student=self.request.user, event__in=Event.objects.active()
        )

    @transaction.atomic
    def perform_destroy(self, instance: Any) -> Any:
        lock_event(instance.event_id)
        instance.soft_delete()
