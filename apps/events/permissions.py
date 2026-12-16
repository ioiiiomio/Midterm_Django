from django.utils.translation import gettext_lazy as _
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.views import APIView

from apps.abstracts.permissions import is_admin

from .models import Event, EventRegistration, EventWaitlistEntry


class IsOrganizerOrAdmin(BasePermission):
    message = _("You do not have permission to perform this action.")

    def has_permission(self, request: Request, view: APIView) -> bool:
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request: Request, view: APIView, obj: Event) -> bool:
        if view.action in {"retrieve", "register", "cancel_registration", "join_waitlist"}:
            return True
        return obj.organizer_id == request.user.pk or is_admin(request.user)


class IsRegistrantOrOrganizer(BasePermission):
    message = _("You do not have permission to perform this action.")

    def has_permission(self, request: Request, view: APIView) -> bool:
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(
        self, request: Request, view: APIView, obj: EventRegistration | EventWaitlistEntry
    ) -> bool:
        runs_the_event = obj.event.organizer_id == request.user.pk or is_admin(request.user)
        if view.action == "check_in":
            return runs_the_event
        return runs_the_event or obj.student_id == request.user.pk
