from django.contrib import admin, messages
from django.db.models import QuerySet
from django.http import HttpRequest
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from unfold.admin import TabularInline

from apps.abstracts.admin import CampusModelAdmin, ReadOnlyInlineMixin, SoftDeleteAdminActions
from apps.tutoring.models import Booking, Review, Subject, TutoringSession, TutorProfile
from apps.tutoring.services import cancel_session


@admin.register(Subject)
class SubjectAdmin(SoftDeleteAdminActions, CampusModelAdmin):
    list_display = ("name", "created_at", "updated_at", "deleted_at")
    list_filter = ("deleted_at",)
    search_fields = ("name", "description")
    readonly_fields = ("created_at", "updated_at", "deleted_at")
    date_hierarchy = "created_at"
    actions = ("soft_delete_selected", "restore_selected")
    fieldsets = (
        (None, {"fields": ("name", "description")}),
        (_("Record dates"), {"fields": ("created_at", "updated_at", "deleted_at")}),
    )


class BookingInline(ReadOnlyInlineMixin, TabularInline):
    model = Booking
    fields = ("student", "status", "created_at", "review_requested_at")


@admin.register(TutorProfile)
class TutorProfileAdmin(SoftDeleteAdminActions, CampusModelAdmin):
    list_display = (
        "user",
        "headline",
        "hourly_rate",
        "is_available",
        "years_experience",
        "deleted_at",
    )
    list_filter = ("is_available", "subjects", "deleted_at")
    search_fields = ("user__email", "user__first_name", "user__last_name", "headline")
    filter_horizontal = ("subjects",)
    autocomplete_fields = ("user",)
    list_select_related = ("user",)
    readonly_fields = ("created_at", "updated_at", "deleted_at")
    date_hierarchy = "created_at"
    actions = ("soft_delete_selected", "restore_selected")
    fieldsets = (
        (None, {"fields": ("user", "headline", "bio", "subjects")}),
        (_("Tutoring details"), {"fields": ("hourly_rate", "years_experience", "is_available")}),
        (_("Record dates"), {"fields": ("created_at", "updated_at", "deleted_at")}),
    )


@admin.register(TutoringSession)
class TutoringSessionAdmin(SoftDeleteAdminActions, CampusModelAdmin):
    list_display = (
        "title",
        "tutor",
        "subject",
        "starts_at",
        "ends_at",
        "capacity",
        "is_cancelled",
        "deleted_at",
    )
    list_filter = ("subject", "is_cancelled", "starts_at", "deleted_at")
    search_fields = ("title", "tutor__user__email", "tutor__user__first_name", "subject__name")
    autocomplete_fields = ("tutor", "subject")
    list_select_related = ("tutor__user", "subject")
    readonly_fields = ("reminder_sent_at", "created_at", "updated_at", "deleted_at")
    date_hierarchy = "starts_at"
    inlines = (BookingInline,)
    actions = (
        "cancel_future_sessions",
        "soft_delete_selected",
        "restore_selected",
    )
    fieldsets = (
        (None, {"fields": ("tutor", "subject", "title", "description")}),
        (
            _("Schedule and access"),
            {
                "fields": (
                    "starts_at",
                    "ends_at",
                    "location",
                    "meeting_url",
                    "capacity",
                    "is_cancelled",
                )
            },
        ),
        (
            _("System fields"),
            {"fields": ("reminder_sent_at", "created_at", "updated_at", "deleted_at")},
        ),
    )

    @admin.action(description=_("Cancel selected future sessions"), permissions=["change"])
    def cancel_future_sessions(
        self,
        request: HttpRequest,
        queryset: QuerySet[TutoringSession],
    ) -> None:
        future = queryset.active().filter(starts_at__gt=timezone.now(), is_cancelled=False)
        cancelled = 0
        for session in future:
            cancel_session(session.pk)
            cancelled += 1
        self.message_user(
            request,
            _("Cancelled %(count)d future sessions.") % {"count": cancelled},
            level=messages.SUCCESS,
        )


@admin.register(Booking)
class BookingAdmin(SoftDeleteAdminActions, CampusModelAdmin):
    list_display = ("student", "session", "status", "created_at", "deleted_at")
    list_filter = ("status", "session__subject", "session__starts_at", "deleted_at")
    search_fields = ("student__email", "student__first_name", "session__title")
    autocomplete_fields = ("student", "session")
    list_select_related = ("student", "session")
    readonly_fields = ("review_requested_at", "created_at", "updated_at", "deleted_at")
    date_hierarchy = "created_at"
    actions = ("soft_delete_selected", "restore_selected")
    fieldsets = (
        (None, {"fields": ("student", "session", "status")}),
        (
            _("System fields"),
            {"fields": ("review_requested_at", "created_at", "updated_at", "deleted_at")},
        ),
    )


@admin.register(Review)
class ReviewAdmin(SoftDeleteAdminActions, CampusModelAdmin):
    list_display = ("booking", "rating", "created_at", "deleted_at")
    list_filter = ("rating", "created_at", "deleted_at")
    search_fields = ("booking__student__email", "booking__session__tutor__user__email", "comment")
    autocomplete_fields = ("booking",)
    # Review.__str__ follows booking -> session -> tutor -> user.
    list_select_related = ("booking__student", "booking__session__tutor__user")
    readonly_fields = ("created_at", "updated_at", "deleted_at")
    date_hierarchy = "created_at"
    actions = ("soft_delete_selected", "restore_selected")
    fieldsets = (
        (None, {"fields": ("booking", "rating", "comment")}),
        (_("Record dates"), {"fields": ("created_at", "updated_at", "deleted_at")}),
    )
