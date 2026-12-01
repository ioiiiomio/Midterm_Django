from typing import Any

from django.core.exceptions import ValidationError as ModelValidationError
from rest_framework import serializers

from .models import Event, EventRegistration, EventWaitlistEntry


class EventSerializer(serializers.ModelSerializer):
    available_spots = serializers.SerializerMethodField()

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
