from datetime import datetime

from django import forms
from django.contrib import admin
from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.utils.translation import gettext_lazy as _

from .models import Event, EventRegistration, EventWaitlistEntry
from .services import lock_event


class EventAdminForm(forms.ModelForm):
    """Admin form for events. Organizer is assigned by the server, never typed in."""

    # Declare the field so admin does not replace it with SplitDateTimeField
    # while retaining our single datetime-local widget.
    date = forms.DateTimeField(
        widget=forms.DateTimeInput(
            format="%Y-%m-%dT%H:%M",
            attrs={"type": "datetime-local"},
        ),
        help_text=_("Enter local campus time (Asia/Almaty)."),
    )

    def clean_date(self) -> datetime:
        date = self.cleaned_data["date"]
        previous = self.instance.date
        # The browser displays minutes. Preserve seconds for an unchanged date,
        # including historical events whose description/location needs correction.
        if self.instance.pk and previous and date == previous.replace(second=0, microsecond=0):
            return previous
        return date

    class Meta:
        model = Event
        fields = ("title", "description", "date", "location", "category", "capacity")
        widgets = {
            "description": forms.Textarea(attrs={"rows": 5}),
        }


@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    form = EventAdminForm
    list_display = ("title", "date", "category", "club", "organizer", "capacity", "deleted_at")
    search_fields = ("title", "description", "location", "organizer__email")
    list_filter = ("category", "date", "deleted_at")
    list_select_related = ("organizer", "club")
    readonly_fields = (
        "organizer",
        "reminder_sent_at",
        "created_at",
        "updated_at",
        "deleted_at",
    )
    # Only admins link an event to a club for now; the API checks the club president (Sprint 1)
    autocomplete_fields = ("club",)
    fields = (*EventAdminForm.Meta.fields, "club", *readonly_fields)
    date_hierarchy = "date"

    def save_model(
        self, request: HttpRequest, obj: Event, form: EventAdminForm, change: bool
    ) -> None:
        if not change:
            obj.organizer = request.user
        super().save_model(request, obj, form, change)

    def changeform_view(
        self,
        request: HttpRequest,
        object_id: str | None = None,
        form_url: str = "",
        extra_context: dict | None = None,
    ) -> HttpResponse:
        # Hold the same parent lock through validation and saving in admin too.
        with transaction.atomic():
            if request.method == "POST" and object_id and object_id.isdecimal():
                lock_event(int(object_id))
            return super().changeform_view(request, object_id, form_url, extra_context)


@admin.register(EventRegistration)
class EventRegistrationAdmin(admin.ModelAdmin):
    list_display = ("event", "student", "registered_at", "attended", "deleted_at")
    search_fields = ("event__title", "student__email", "student__first_name", "student__last_name")
    list_filter = ("event__category", "attended", "registered_at", "deleted_at")
    list_select_related = ("event", "student")
    readonly_fields = (
        "event",
        "student",
        "registered_at",
        "attended",
        "created_at",
        "updated_at",
        "deleted_at",
    )

    def has_add_permission(self, request: HttpRequest) -> bool:
        # Add through the event page so the capacity service cannot be bypassed.
        return False

    def has_change_permission(
        self, request: HttpRequest, obj: EventRegistration | None = None
    ) -> bool:
        return False


@admin.register(EventWaitlistEntry)
class EventWaitlistEntryAdmin(admin.ModelAdmin):
    list_display = ("event", "position", "student", "created_at", "deleted_at")
    search_fields = ("event__title", "student__email")
    list_filter = ("deleted_at",)
    list_select_related = ("event", "student")
    readonly_fields = ("event", "student", "position", "created_at", "updated_at", "deleted_at")

    def has_add_permission(self, request: HttpRequest) -> bool:
        # Students join the waitlist through the API, inside the event lock.
        return False
