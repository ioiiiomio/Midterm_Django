from datetime import datetime

from django import forms
from django.contrib import admin
from django.contrib.admin.options import InlineModelAdmin
from django.db import transaction
from django.db.models import Count, Q, QuerySet
from django.http import HttpRequest, HttpResponse
from django.utils.text import capfirst
from django.utils.translation import gettext_lazy as _
from unfold.admin import TabularInline
from unfold.widgets import UnfoldAdminTextareaWidget, UnfoldAdminTextInputWidget

from apps.abstracts.admin import CampusModelAdmin, ReadOnlyInlineMixin

from .models import Event, EventRegistration, EventWaitlistEntry
from .services import cancel_registration, lock_event


class EventDateInput(UnfoldAdminTextInputWidget, forms.DateTimeInput):
    """One browser date-and-time picker in unfold's style."""

    input_type = "datetime-local"

    def __init__(self) -> None:
        super().__init__()
        self.format = "%Y-%m-%dT%H:%M"


class EventAdminForm(forms.ModelForm):
    """Admin form for events. Organizer is assigned by the server, never typed in."""

    # Declare the field so admin does not replace it with SplitDateTimeField
    # while retaining our single datetime-local widget.
    date = forms.DateTimeField(
        label=capfirst(_("date")),
        widget=EventDateInput(),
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
            "description": UnfoldAdminTextareaWidget(attrs={"rows": 5}),
        }


class EventPeopleInline(ReadOnlyInlineMixin, TabularInline):
    """Read-only: seats are given out and freed only inside the event lock (services.py)."""

    show_change_link = True

    def get_queryset(self, request: HttpRequest) -> QuerySet:
        return super().get_queryset(request).select_related("event", "student")


class EventRegistrationInline(EventPeopleInline):
    model = EventRegistration
    fields = ("student", "registered_at", "attended", "deleted_at")


class EventWaitlistInline(EventPeopleInline):
    model = EventWaitlistEntry
    fields = ("student", "position", "created_at", "deleted_at")


@admin.register(Event)
class EventAdmin(CampusModelAdmin):
    form = EventAdminForm
    list_display = (
        "title",
        "date",
        "capacity",
        "registered_count",
        "waiting_count",
        "category",
        "club",
        "organizer",
        "deleted_at",
    )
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
    fieldsets = (
        (None, {"fields": ("title", "description", "category")}),
        (_("Place and time"), {"fields": ("date", "location", "capacity")}),
        (_("Who runs it"), {"fields": ("organizer", "club")}),
        (
            _("Date and time information"),
            {"fields": ("reminder_sent_at", "created_at", "updated_at", "deleted_at")},
        ),
    )
    date_hierarchy = "date"
    list_per_page = 50
    actions = ("cancel_events", "restore_events")

    def get_inlines(
        self, request: HttpRequest, obj: Event | None
    ) -> tuple[type[InlineModelAdmin], ...]:
        # a new event has nobody to show yet
        return (EventRegistrationInline, EventWaitlistInline) if obj else ()

    def get_queryset(self, request: HttpRequest) -> QuerySet[Event]:
        # both counts come with the list query instead of two queries per row;
        # distinct, because two joins would multiply the rows
        return (
            super()
            .get_queryset(request)
            .annotate(
                active_registrations=Count(
                    "registrations",
                    filter=Q(registrations__deleted_at__isnull=True),
                    distinct=True,
                ),
                active_waitlist=Count(
                    "waitlist", filter=Q(waitlist__deleted_at__isnull=True), distinct=True
                ),
            )
        )

    @admin.display(description=_("registered"), ordering="active_registrations")
    def registered_count(self, obj: Event) -> int:
        return obj.active_registrations

    @admin.display(description=_("waiting"), ordering="active_waitlist")
    def waiting_count(self, obj: Event) -> int:
        return obj.active_waitlist

    # Saved one by one, not with .update(): the post_save signal emails the
    # participants and clears the cached lists, same as DELETE in the API.

    @admin.action(
        description=_("Cancel selected events and tell the participants"), permissions=["delete"]
    )
    def cancel_events(self, request: HttpRequest, queryset: QuerySet[Event]) -> None:
        # always locked in the same order, so two admins can't deadlock
        pks = sorted(queryset.active().values_list("pk", flat=True))
        with transaction.atomic():
            for pk in pks:
                lock_event(pk).soft_delete()
        self.message_user(request, _("Events cancelled: %(count)d.") % {"count": len(pks)})

    @admin.action(
        description=_("Restore selected events and tell the participants"), permissions=["change"]
    )
    def restore_events(self, request: HttpRequest, queryset: QuerySet[Event]) -> None:
        # a fresh query: Postgres can't lock rows of a queryset with COUNT in it
        pks = list(queryset.deleted().values_list("pk", flat=True))
        with transaction.atomic():
            events = list(
                Event.objects.deleted().filter(pk__in=pks).order_by("pk").select_for_update()
            )
            for event in events:
                event.deleted_at = None
                event.save(update_fields=["deleted_at", "updated_at"])
        self.message_user(request, _("Events restored: %(count)d.") % {"count": len(events)})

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
class EventRegistrationAdmin(CampusModelAdmin):
    list_display = ("event", "student", "registered_at", "attended", "deleted_at")
    search_fields = ("event__title", "student__email", "student__first_name", "student__last_name")
    list_filter = ("event__category", "attended", "registered_at", "deleted_at")
    list_select_related = ("event", "student")
    fieldsets = (
        (None, {"fields": ("event", "student", "attended")}),
        (_("Emails"), {"fields": ("confirmation_sent_at", "reminder_sent_at")}),
        (
            _("Date and time information"),
            {"fields": ("registered_at", "created_at", "updated_at", "deleted_at")},
        ),
    )
    date_hierarchy = "registered_at"
    list_per_page = 50
    actions = ("cancel_registrations",)

    def has_add_permission(self, request: HttpRequest) -> bool:
        # Add through the event page so the capacity service cannot be bypassed.
        return False

    def has_change_permission(
        self, request: HttpRequest, obj: EventRegistration | None = None
    ) -> bool:
        return False

    @admin.action(
        description=_("Cancel selected registrations and free the seats"), permissions=["delete"]
    )
    def cancel_registrations(
        self, request: HttpRequest, queryset: QuerySet[EventRegistration]
    ) -> None:
        # the same service as the API: the next student on the waitlist gets the seat
        rows = queryset.active().filter(event__in=Event.objects.active())
        with transaction.atomic():
            count = sum(
                cancel_registration(event_id, student_id)
                for event_id, student_id in sorted(rows.values_list("event_id", "student_id"))
            )
        self.message_user(request, _("Registrations cancelled: %(count)d.") % {"count": count})


@admin.register(EventWaitlistEntry)
class EventWaitlistEntryAdmin(CampusModelAdmin):
    list_display = ("event", "position", "student", "created_at", "deleted_at")
    search_fields = ("event__title", "student__email", "student__first_name", "student__last_name")
    list_filter = ("event__category", "created_at", "deleted_at")
    list_select_related = ("event", "student")
    readonly_fields = ("event", "student", "position", "created_at", "updated_at", "deleted_at")
    fieldsets = (
        (None, {"fields": ("event", "student", "position")}),
        (_("Date and time information"), {"fields": ("created_at", "updated_at", "deleted_at")}),
    )
    date_hierarchy = "created_at"
    list_per_page = 50
    actions = ("remove_from_waitlist",)

    def has_add_permission(self, request: HttpRequest) -> bool:
        # Students join the waitlist through the API, inside the event lock.
        return False

    @admin.action(
        description=_("Remove selected students from the waitlist"), permissions=["delete"]
    )
    def remove_from_waitlist(
        self, request: HttpRequest, queryset: QuerySet[EventWaitlistEntry]
    ) -> None:
        rows = queryset.active().filter(event__in=Event.objects.active())
        with transaction.atomic():
            for event_id in sorted(set(rows.values_list("event_id", flat=True))):
                lock_event(event_id)
            # read after the locks: someone may have just got a seat
            entries = list(rows)
            for entry in entries:
                entry.soft_delete()
        self.message_user(
            request, _("Removed from the waitlist: %(count)d.") % {"count": len(entries)}
        )
