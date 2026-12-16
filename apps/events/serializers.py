from django.core.exceptions import ValidationError as ModelValidationError
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from apps.clubs.models import Club
from apps.clubs.serializers import ClubSummarySerializer
from apps.users.models import User
from apps.users.serializers import UserShortSerializer

from .models import Event, EventRegistration, EventWaitlistEntry


TEXT_ERRORS = {
    "required": _("This field is required."),
    "blank": _("This field may not be blank."),
    "null": _("This field may not be null."),
    "invalid": _("Enter valid text."),
    "max_length": _("Ensure this field has no more than {max_length} characters."),
}


# --- Events: read -----------------------------------------------------------


class OrganizerSerializer(serializers.ModelSerializer):
    """Who runs the event. No email: every logged-in user sees the event list."""

    class Meta:
        model = User
        fields = ("id", "full_name")
        read_only_fields = fields


class EventListSerializer(serializers.ModelSerializer):
    """Row of the event list.

    organizer and club come with the same query (select_related), the counts are
    annotated in EventViewSet.get_queryset(). The list is cached for everyone, so
    nothing here may depend on who is asking.
    """

    organizer = OrganizerSerializer(read_only=True)
    club = ClubSummarySerializer(read_only=True, allow_null=True)
    # annotated as spots_left: Event.available_spots is a property and can't be set
    available_spots = serializers.IntegerField(
        source="spots_left", read_only=True, label=_("available spots")
    )
    registrations_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Event
        fields = (
            "id",
            "title",
            "description",
            "date",
            "location",
            "category",
            "organizer",
            "capacity",
            "club",
            "available_spots",
            "registrations_count",
        )
        read_only_fields = fields


class EventDetailSerializer(EventListSerializer):
    """One event, also the answer to create and update."""

    waitlist_count = serializers.IntegerField(read_only=True)
    is_registered = serializers.BooleanField(read_only=True)

    class Meta(EventListSerializer.Meta):
        fields = (
            *EventListSerializer.Meta.fields,
            "waitlist_count",
            "is_registered",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields


# --- Events: write ----------------------------------------------------------


class EventCreateSerializer(serializers.ModelSerializer):
    """Body of POST. The organizer is the logged-in user, never taken from the body."""

    title = serializers.CharField(label=_("title"), max_length=200, error_messages=TEXT_ERRORS)
    description = serializers.CharField(label=_("description"), error_messages=TEXT_ERRORS)
    location = serializers.CharField(
        label=_("location"), max_length=200, error_messages=TEXT_ERRORS
    )
    date = serializers.DateTimeField(
        label=_("date"),
        error_messages={**TEXT_ERRORS, "invalid": _("Enter a valid date and time.")},
    )
    capacity = serializers.IntegerField(
        label=_("capacity"),
        min_value=1,
        error_messages={
            **TEXT_ERRORS,
            "invalid": _("Enter a whole number."),
            "min_value": _("Capacity must be at least one."),
        },
    )
    category = serializers.ChoiceField(
        label=_("category"),
        choices=Event.Category.choices,
        error_messages={**TEXT_ERRORS, "invalid_choice": _("Select a valid event category.")},
    )
    club = serializers.PrimaryKeyRelatedField(
        label=_("hosting club"),
        queryset=Club.objects.active(),
        required=False,
        allow_null=True,
        error_messages={
            "does_not_exist": _("Select an active hosting club."),
            "incorrect_type": _("Select an active hosting club."),
        },
    )

    class Meta:
        model = Event
        fields = ("title", "description", "date", "location", "category", "capacity", "club")

    def get_event_to_check(self) -> Event:
        return Event(organizer=self.context["request"].user)

    def validate(self, attrs: dict[str, object]) -> dict[str, object]:
        event = self.get_event_to_check()
        for key, value in attrs.items():
            setattr(event, key, value)
        try:
            event.full_clean()
        except ModelValidationError as error:
            raise serializers.ValidationError(error.message_dict) from error
        return attrs


class EventUpdateSerializer(EventCreateSerializer):
    """Body of PUT / PATCH. Capacity can't go below the number of participants."""

    def get_event_to_check(self) -> Event:
        # a separate copy, so a rejected body leaves self.instance untouched
        return Event.objects.get(pk=self.instance.pk)


# --- Registrations and waitlist ---------------------------------------------


class EventShortSerializer(serializers.ModelSerializer):
    """An event nested inside a registration or a waitlist entry."""

    class Meta:
        model = Event
        fields = ("id", "title", "date", "location")
        read_only_fields = fields


class RegistrationSerializer(serializers.ModelSerializer):
    """Read only: students register through /events/<id>/register/.

    The student's email is here on purpose: only the student, the organizer and
    admins can see a registration.
    """

    event = EventShortSerializer(read_only=True)
    student = UserShortSerializer(read_only=True)

    class Meta:
        model = EventRegistration
        fields = ("id", "event", "student", "registered_at", "attended")
        read_only_fields = fields


class WaitlistSerializer(serializers.ModelSerializer):
    """Read only: students join through /events/<id>/join_waitlist/."""

    event = EventShortSerializer(read_only=True)
    student = UserShortSerializer(read_only=True)

    class Meta:
        model = EventWaitlistEntry
        fields = ("id", "event", "student", "position")
        read_only_fields = fields
