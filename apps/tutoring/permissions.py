from datetime import timedelta

from django.db.models import Model
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from rest_framework.permissions import SAFE_METHODS, BasePermission
from rest_framework.request import Request
from rest_framework.views import APIView

from apps.tutoring.models import TutorProfile
from apps.users.models import User


class IsTutorOwner(BasePermission):
    message = _("Only the tutor who owns this profile or session can manage it.")

    def has_permission(self, request: Request, view: APIView) -> bool:
        if not request.user.is_authenticated:
            return False
        if request.method in SAFE_METHODS and getattr(view, "action", "") not in {
            "me",
            "students",
            "my_schedule",
        }:
            return True
        return request.user.role == User.Role.TUTOR

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        if not self.has_permission(request, view):
            return False
        if request.method in SAFE_METHODS and getattr(view, "action", "") != "students":
            return True
        owner_id = obj.user_id if isinstance(obj, TutorProfile) else obj.tutor.user_id
        return owner_id == request.user.pk


class IsBookingStudent(BasePermission):
    message = _("Only the student who owns this booking can access it.")

    def has_permission(self, request: Request, view: APIView) -> bool:
        if not request.user.is_authenticated:
            return False
        if getattr(view, "action", "") in {"create", "book"}:
            return request.user.role == User.Role.STUDENT
        return True

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        if not self.has_permission(request, view):
            return False
        if getattr(view, "action", "") == "book":
            return True  # The target is a session; the new booking owner comes from the token.
        return obj.student_id == request.user.pk


class IsReviewAuthor(BasePermission):
    message = _("Only the author can change a review; editing is allowed for 7 days.")

    def has_permission(self, request: Request, view: APIView) -> bool:
        return bool(
            request.user.is_authenticated
            and (request.method in SAFE_METHODS or request.user.role == User.Role.STUDENT)
        )

    def has_object_permission(self, request: Request, view: APIView, obj: Model) -> bool:
        if not self.has_permission(request, view):
            return False
        if request.method in SAFE_METHODS:
            return True
        if obj.booking.student_id != request.user.pk:
            return False
        return request.method == "DELETE" or timezone.now() < obj.created_at + timedelta(days=7)
