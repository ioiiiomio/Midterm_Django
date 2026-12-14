from typing import Any

from django.db import transaction
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from apps.abstracts.permissions import is_admin
from apps.tutoring.models import Booking, Review, Subject, TutoringSession, TutorProfile
from apps.tutoring.services import book_session, clean_and_save, visible_sessions


class CleanModelSerializer(serializers.ModelSerializer):
    @transaction.atomic
    def create(self, validated_data: dict[str, Any]) -> Any:
        instance = self.Meta.model(**validated_data)
        clean_and_save(instance)
        return instance

    @transaction.atomic
    def update(self, instance: Any, validated_data: dict[str, Any]) -> Any:
        for name, value in validated_data.items():
            setattr(instance, name, value)
        clean_and_save(instance)
        return instance


class TutorProfileSerializer(CleanModelSerializer):
    subjects = serializers.PrimaryKeyRelatedField(queryset=Subject.objects.active(), many=True)
    tutor_name = serializers.CharField(source="user.full_name", read_only=True)

    class Meta:
        model = TutorProfile
        fields = (
            "id",
            "user",
            "tutor_name",
            "headline",
            "bio",
            "subjects",
            "hourly_rate",
            "years_experience",
            "is_available",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("user", "created_at", "updated_at")

    @transaction.atomic
    def create(self, validated_data: dict[str, Any]) -> TutorProfile:
        subjects = validated_data.pop("subjects", [])
        instance = super().create(validated_data)
        instance.subjects.set(subjects)
        return instance

    @transaction.atomic
    def update(self, instance: TutorProfile, validated_data: dict[str, Any]) -> TutorProfile:
        subjects = validated_data.pop("subjects", None)
        instance = super().update(instance, validated_data)
        if subjects is not None:
            instance.subjects.set(subjects)
        return instance


class TutoringSessionSerializer(CleanModelSerializer):
    subject = serializers.PrimaryKeyRelatedField(queryset=Subject.objects.active())
    # from services.with_seats(); computed here only for a single saved session
    booked_count = serializers.SerializerMethodField()
    spots_left = serializers.SerializerMethodField()

    class Meta:
        model = TutoringSession
        fields = (
            "id",
            "tutor",
            "subject",
            "title",
            "description",
            "starts_at",
            "ends_at",
            "location",
            "meeting_url",
            "capacity",
            "booked_count",
            "spots_left",
            "is_cancelled",
            "created_at",
            "updated_at",
        )
        read_only_fields = (
            "tutor",
            "is_cancelled",
            "created_at",
            "updated_at",
        )

    def _booked_count(self, obj: TutoringSession) -> int:
        annotated = getattr(obj, "booked_count", None)
        if annotated is not None:
            return annotated
        return obj.bookings.active().filter(status=Booking.Status.CONFIRMED).count()

    def get_booked_count(self, obj: TutoringSession) -> int:
        return self._booked_count(obj)

    def get_spots_left(self, obj: TutoringSession) -> int:
        return max(obj.capacity - self._booked_count(obj), 0)

    def _can_see_meeting_url(self, obj: TutoringSession) -> bool:
        request = self.context.get("request")
        user = getattr(request, "user", None)
        if user is None or not user.is_authenticated:
            return False
        if is_admin(user) or obj.tutor.user_id == user.pk:
            return True
        annotated = getattr(obj, "viewer_has_booking", None)
        if annotated is not None:
            return annotated
        return (
            obj.bookings.active()
            .filter(student=user, status=Booking.Status.CONFIRMED)
            .exists()
        )

    def to_representation(self, instance: TutoringSession) -> dict[str, Any]:
        data = super().to_representation(instance)
        # the link is the way into the session: only its tutor and booked students
        if not self._can_see_meeting_url(instance):
            data["meeting_url"] = None
        return data


class BookingSerializer(serializers.ModelSerializer):
    session = serializers.PrimaryKeyRelatedField(queryset=visible_sessions())

    class Meta:
        model = Booking
        fields = ("id", "student", "session", "status", "created_at")
        read_only_fields = ("student", "status", "created_at")
        validators = []  # Rebooking restores the existing unique (student, session) row.

    def create(self, validated_data: dict[str, Any]) -> Booking:
        return book_session(validated_data["student"], validated_data["session"].pk)


class ReviewSerializer(CleanModelSerializer):
    booking = serializers.PrimaryKeyRelatedField(queryset=Booking.objects.none())

    class Meta:
        model = Review
        fields = ("id", "booking", "rating", "comment", "created_at", "updated_at")
        read_only_fields = ("created_at", "updated_at")

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        request = self.context.get("request")
        if request and request.user.is_authenticated:
            self.fields["booking"].queryset = Booking.objects.active().filter(
                student=request.user,
                session__in=visible_sessions(),
            )

    def validate_booking(self, value: Booking) -> Booking:
        if self.instance and value.pk != self.instance.booking_id:
            raise serializers.ValidationError(_("A review's booking cannot be changed."))
        return value

    @transaction.atomic
    def create(self, validated_data: dict[str, Any]) -> Review:
        Booking.objects.select_for_update().get(pk=validated_data["booking"].pk)
        return super().create(validated_data)


class TutorStatsSerializer(serializers.Serializer):
    average_rating = serializers.FloatField(allow_null=True)
    review_count = serializers.IntegerField()
    sessions_taught = serializers.IntegerField()


class EmptySerializer(serializers.Serializer):
    pass
