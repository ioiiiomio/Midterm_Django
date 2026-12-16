from typing import cast

from django.db import transaction
from django.db.models import Model
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers
from rest_framework.request import Request

from apps.abstracts.permissions import is_admin
from apps.tutoring.models import Booking, Review, Subject, TutoringSession, TutorProfile
from apps.tutoring.services import book_session, clean_and_save, visible_sessions
from apps.users.models import User


class CleanModelSerializer(serializers.ModelSerializer):
    @transaction.atomic
    def create(self, validated_data: dict[str, object]) -> Model:
        instance = cast(type[Model], self.Meta.model)(**validated_data)
        clean_and_save(instance)
        return instance

    @transaction.atomic
    def update(self, instance: Model, validated_data: dict[str, object]) -> Model:
        for name, value in validated_data.items():
            setattr(instance, name, value)
        clean_and_save(instance)
        return instance


class SubjectNestedSerializer(serializers.ModelSerializer):
    class Meta:
        model = Subject
        fields = ("id", "name")


class TutorProfileListSerializer(serializers.ModelSerializer):
    tutor_name = serializers.CharField(source="user.full_name", read_only=True)
    subjects = SubjectNestedSerializer(many=True, read_only=True)
    average_rating = serializers.FloatField(read_only=True, allow_null=True)
    reviews_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = TutorProfile
        fields = (
            "id",
            "tutor_name",
            "headline",
            "subjects",
            "hourly_rate",
            "average_rating",
            "reviews_count",
            "is_available",
        )


class TutorProfileDetailSerializer(TutorProfileListSerializer):
    user = serializers.IntegerField(source="user_id", read_only=True)
    sessions_taught = serializers.IntegerField(read_only=True)

    class Meta(TutorProfileListSerializer.Meta):
        fields = (
            *TutorProfileListSerializer.Meta.fields,
            "bio",
            "years_experience",
            "sessions_taught",
            "user",
            "created_at",
            "updated_at",
        )


class TutorProfileCreateSerializer(CleanModelSerializer):
    subjects = serializers.PrimaryKeyRelatedField(
        queryset=Subject.objects.active(),
        many=True,
    )

    class Meta:
        model = TutorProfile
        fields = ("headline", "bio", "subjects", "hourly_rate", "years_experience", "is_available")

    @transaction.atomic
    def create(self, validated_data: dict[str, object]) -> TutorProfile:
        subjects = cast(list[Subject], validated_data.pop("subjects", []))
        instance = super().create(validated_data)
        profile = cast(TutorProfile, instance)
        profile.subjects.set(subjects)
        return profile


class TutorProfileUpdateSerializer(TutorProfileCreateSerializer):
    class Meta(TutorProfileCreateSerializer.Meta):
        fields = TutorProfileCreateSerializer.Meta.fields

    @transaction.atomic
    def update(
        self,
        instance: TutorProfile,
        validated_data: dict[str, object],
    ) -> TutorProfile:
        subjects = cast(list[Subject] | None, validated_data.pop("subjects", None))
        updated = cast(TutorProfile, super().update(instance, validated_data))
        if subjects is not None:
            updated.subjects.set(subjects)
        return updated


class TutorProfileNestedSerializer(serializers.ModelSerializer):
    tutor_name = serializers.CharField(source="user.full_name", read_only=True)
    average_rating = serializers.FloatField(read_only=True, allow_null=True)

    class Meta:
        model = TutorProfile
        fields = ("id", "tutor_name", "headline", "average_rating")


class SessionListSerializer(serializers.ModelSerializer):
    tutor = TutorProfileNestedSerializer(read_only=True)
    subject = SubjectNestedSerializer(read_only=True)
    booked_count = serializers.IntegerField(read_only=True)
    spots_left = serializers.IntegerField(read_only=True)
    meeting_url = serializers.SerializerMethodField()

    class Meta:
        model = TutoringSession
        fields = (
            "id",
            "tutor",
            "subject",
            "title",
            "starts_at",
            "ends_at",
            "capacity",
            "booked_count",
            "spots_left",
            "meeting_url",
            "is_cancelled",
        )

    def get_meeting_url(self, session: TutoringSession) -> str | None:
        request = self.context.get("request")
        user = cast(Request | None, request).user if request else None
        if user is None or not user.is_authenticated:
            return None
        if is_admin(user) or session.tutor.user_id == user.pk:
            return session.meeting_url or None
        if getattr(session, "viewer_has_booking", False):
            return session.meeting_url or None
        return None


class SessionDetailSerializer(serializers.ModelSerializer):
    booked_count = serializers.IntegerField(read_only=True)
    spots_left = serializers.IntegerField(read_only=True)
    meeting_url = serializers.SerializerMethodField()

    class Meta(SessionListSerializer.Meta):
        fields = (
            "id",
            "tutor",
            "subject",
            "title",
            "starts_at",
            "ends_at",
            "capacity",
            "booked_count",
            "spots_left",
            "meeting_url",
            "is_cancelled",
            "description",
            "location",
            "created_at",
            "updated_at",
        )

    def get_meeting_url(self, session: TutoringSession) -> str | None:
        return SessionListSerializer(context=self.context).get_meeting_url(session)


class SessionCreateSerializer(CleanModelSerializer):
    subject = serializers.PrimaryKeyRelatedField(queryset=Subject.objects.active())

    class Meta:
        model = TutoringSession
        fields = (
            "subject",
            "title",
            "description",
            "starts_at",
            "ends_at",
            "location",
            "meeting_url",
            "capacity",
        )


class SessionUpdateSerializer(SessionCreateSerializer):
    class Meta(SessionCreateSerializer.Meta):
        fields = SessionCreateSerializer.Meta.fields


class SessionNestedSerializer(serializers.ModelSerializer):
    tutor = TutorProfileNestedSerializer(read_only=True)
    subject = SubjectNestedSerializer(read_only=True)
    booked_count = serializers.IntegerField(read_only=True)
    spots_left = serializers.IntegerField(read_only=True)
    meeting_url = serializers.SerializerMethodField()

    class Meta:
        model = TutoringSession
        fields = (
            "id",
            "tutor",
            "subject",
            "title",
            "starts_at",
            "ends_at",
            "booked_count",
            "spots_left",
            "meeting_url",
        )

    def get_meeting_url(self, session: TutoringSession) -> str | None:
        return SessionListSerializer(context=self.context).get_meeting_url(session)


class BookingListSerializer(serializers.ModelSerializer):
    session = SessionNestedSerializer(read_only=True)
    student = serializers.IntegerField(source="student_id", read_only=True)

    class Meta:
        model = Booking
        fields = ("id", "student", "session", "status", "created_at")


class BookingDetailSerializer(BookingListSerializer):
    student_name = serializers.CharField(source="student.full_name", read_only=True)

    class Meta(BookingListSerializer.Meta):
        fields = (*BookingListSerializer.Meta.fields, "student_name")


class BookingStudentSerializer(serializers.ModelSerializer):
    student_name = serializers.CharField(source="student.full_name", read_only=True)

    class Meta:
        model = Booking
        fields = ("id", "student", "student_name", "status", "created_at")


class BookingCreateSerializer(serializers.ModelSerializer):
    session = serializers.PrimaryKeyRelatedField(queryset=visible_sessions())

    class Meta:
        model = Booking
        fields = ("session",)

    def create(self, validated_data: dict[str, object]) -> Booking:
        request = cast(Request, self.context["request"])
        session = cast(TutoringSession, validated_data["session"])
        return book_session(cast(User, request.user), session.pk)


class ReviewListSerializer(serializers.ModelSerializer):
    student_name = serializers.CharField(source="booking.student.full_name", read_only=True)
    tutor_name = serializers.CharField(
        source="booking.session.tutor.user.full_name",
        read_only=True,
    )
    session_title = serializers.CharField(source="booking.session.title", read_only=True)

    class Meta:
        model = Review
        fields = (
            "id",
            "student_name",
            "tutor_name",
            "session_title",
            "rating",
            "comment",
            "created_at",
        )


class ReviewDetailSerializer(ReviewListSerializer):
    booking_id = serializers.IntegerField(read_only=True)

    class Meta(ReviewListSerializer.Meta):
        fields = (*ReviewListSerializer.Meta.fields, "booking_id", "updated_at")


class ReviewCreateSerializer(CleanModelSerializer):
    booking = serializers.PrimaryKeyRelatedField(queryset=Booking.objects.none())

    class Meta:
        model = Review
        fields = ("booking", "rating", "comment")

    def get_fields(self) -> dict[str, serializers.Field]:
        fields = super().get_fields()
        request = self.context.get("request")
        if "booking" in fields and request and request.user.is_authenticated:
            fields["booking"].queryset = Booking.objects.active().filter(
                student=request.user,
                session__in=visible_sessions(),
            )
        return fields

    def validate_booking(self, value: Booking) -> Booking:
        if self.instance and value.pk != self.instance.booking_id:
            raise serializers.ValidationError(_("A review's booking cannot be changed."))
        return value

    @transaction.atomic
    def create(self, validated_data: dict[str, object]) -> Review:
        booking = cast(Booking, validated_data["booking"])
        Booking.objects.select_for_update().get(pk=booking.pk)
        return cast(Review, super().create(validated_data))


class ReviewUpdateSerializer(ReviewCreateSerializer):
    booking = serializers.PrimaryKeyRelatedField(queryset=Booking.objects.none())

    class Meta(ReviewCreateSerializer.Meta):
        fields = ("booking", "rating", "comment")


class TutorStatsSerializer(serializers.Serializer):
    average_rating = serializers.FloatField(allow_null=True)
    review_count = serializers.IntegerField()
    sessions_taught = serializers.IntegerField()


class EmptySerializer(serializers.Serializer):
    pass
