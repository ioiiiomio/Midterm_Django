from django.contrib import admin
from django.db import transaction
from django.db.models import QuerySet
from django.http import HttpRequest
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from .cache import invalidate_club_lists
from .models import Club, ClubAnnouncement, Membership
from .tasks import notify_applicant_decision


class MembershipInline(admin.TabularInline):
    """Members and requests right on the club page."""

    model = Membership
    extra = 0
    fields = ("user", "status", "role", "joined_at", "deleted_at")
    readonly_fields = ("joined_at", "deleted_at")
    autocomplete_fields = ("user",)
    show_change_link = True


@admin.register(Club)
class ClubAdmin(admin.ModelAdmin):
    list_display = ("name", "category", "president", "created_at", "deleted_at")
    list_filter = ("category", "created_at", "deleted_at")
    search_fields = ("name", "description", "president__email")
    readonly_fields = ("created_at", "updated_at", "deleted_at")
    list_select_related = ("president",)
    autocomplete_fields = ("president",)
    fieldsets = (
        (None, {"fields": ("name", "category", "description", "logo")}),
        (_("Management"), {"fields": ("president",)}),
        (_("Dates"), {"fields": ("created_at", "updated_at", "deleted_at")}),
    )
    inlines = (MembershipInline,)


@admin.register(Membership)
class MembershipAdmin(admin.ModelAdmin):
    list_display = ("club", "user", "status", "role", "joined_at", "deleted_at")
    list_filter = ("status", "role", "joined_at")
    search_fields = ("club__name", "user__email")
    readonly_fields = ("joined_at", "created_at", "updated_at", "deleted_at")
    list_select_related = ("club", "user")
    autocomplete_fields = ("club", "user")
    actions = ("approve_requests", "reject_requests")

    def _decide(self, request: HttpRequest, queryset: QuerySet, status: str) -> None:
        """Same rules as the API approve / reject: only pending requests, applicant notified."""
        with transaction.atomic():
            pending = list(
                queryset.active().select_for_update().filter(status=Membership.Status.PENDING)
            )
            for membership in pending:
                membership.status = status
                fields = ["status", "updated_at"]
                if status == Membership.Status.APPROVED:
                    membership.role = Membership.Role.MEMBER
                    membership.joined_at = timezone.now()
                    fields += ["role", "joined_at"]
                membership.save(update_fields=fields)
                membership_id = membership.pk
                transaction.on_commit(
                    lambda membership_id=membership_id: notify_applicant_decision.delay(
                        membership_id
                    )
                )
            invalidate_club_lists()
        self.message_user(request, _("Requests updated: %(count)d.") % {"count": len(pending)})

    @admin.action(description=_("Approve selected requests"))
    def approve_requests(self, request: HttpRequest, queryset: QuerySet) -> None:
        self._decide(request, queryset, Membership.Status.APPROVED)

    @admin.action(description=_("Reject selected requests"))
    def reject_requests(self, request: HttpRequest, queryset: QuerySet) -> None:
        self._decide(request, queryset, Membership.Status.REJECTED)


@admin.register(ClubAnnouncement)
class ClubAnnouncementAdmin(admin.ModelAdmin):
    list_display = ("title", "club", "author", "is_pinned", "created_at")
    list_filter = ("is_pinned", "club")
    search_fields = ("title", "body", "club__name", "author__email")
    list_select_related = ("club", "author")
    autocomplete_fields = ("club", "author")
    readonly_fields = ("created_at", "updated_at", "deleted_at")
