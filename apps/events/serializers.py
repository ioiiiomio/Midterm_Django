from typing import Any

from django.core.exceptions import ValidationError as ModelValidationError
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from apps.clubs.models import Club

from .models import Event, EventRegistration, EventWaitlistEntry


TEXT_ERRORS = {
    "required": _("This field is required."),
    "blank": _("This field may not be blank."),
    "null": _("This field may not be null."),
    "invalid": _("Enter valid text."),
    "max_length": _("Ensure this field has no more than {max_length} characters."),
}


class EventSerializer(serializers.ModelSerializer):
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
    available_spots = serializers.SerializerMethodField(label=_("available spots"))

    def get_available_spots(self, obj: Event) -> int:
        from .cache import spots

        return spots(obj)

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
        )
        read_only_fields = ("organizer",)

    def validate(self, attrs: Any) -> Any:
        obj = Event.objects.get(pk=self.instance.pk) if self.instance else Event()
        for key, value in attrs.items():
            setattr(obj, key, value)
        if not self.instance:
            obj.organizer = self.context["request"].user
        try:
            obj.full_clean()
        except ModelValidationError as error:
            raise serializers.ValidationError(error.message_dict) from error
        return attrs


class RegistrationSerializer(serializers.ModelSerializer):
    class Meta:
        model = EventRegistration
        fields = ("id", "event", "student", "registered_at", "attended")
        read_only_fields = fields


class WaitlistSerializer(serializers.ModelSerializer):
    class Meta:
        model = EventWaitlistEntry
        fields = ("id", "event", "student", "position")
        read_only_fields = fields
