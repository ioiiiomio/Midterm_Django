from django.contrib import admin

from .models import Club, ClubAnnouncement, Membership


@admin.register(Club)
class ClubAdmin(admin.ModelAdmin):
    list_display = ("name", "category", "president", "created_at", "deleted_at")
    list_filter = ("category", "created_at")
    search_fields = ("name", "description", "president__email")
    readonly_fields = ("created_at", "updated_at")


@admin.register(Membership)
class MembershipAdmin(admin.ModelAdmin):
    list_display = ("club", "user", "status", "role", "joined_at")
    list_filter = ("status", "role", "joined_at")
    search_fields = ("club__name", "user__email")
    readonly_fields = ("joined_at", "created_at", "updated_at")


@admin.register(ClubAnnouncement)
class ClubAnnouncementAdmin(admin.ModelAdmin):
    list_display = ("title", "club", "author", "is_pinned", "created_at")
    list_filter = ("is_pinned", "club")
    search_fields = ("title", "body", "club__name", "author__email")
    raw_id_fields = ("club", "author")
    readonly_fields = ("created_at", "updated_at")
