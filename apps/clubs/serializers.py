from django.contrib.auth import get_user_model
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from apps.clubs.models import Club, ClubAnnouncement, Membership


User = get_user_model()


class ClubUserSummarySerializer(serializers.ModelSerializer):
    full_name = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ("id", "email", "first_name", "last_name", "full_name")
        read_only_fields = fields

    def get_full_name(self, obj: object) -> str:
        first = getattr(obj, "first_name", "")
        last = getattr(obj, "last_name", "")
        email = getattr(obj, "email", "")
        return f"{first} {last}".strip() or str(email)


class ClubSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = Club
        fields = ("id", "name", "category")
        read_only_fields = fields


class ClubAnnouncementNestedSerializer(serializers.ModelSerializer):
    author = ClubUserSummarySerializer(read_only=True)

    class Meta:
        model = ClubAnnouncement
        fields = ("id", "title", "body", "is_pinned", "author", "created_at")
        read_only_fields = fields


class ClubListSerializer(serializers.ModelSerializer):
    president = ClubUserSummarySerializer(read_only=True)
    president_email = serializers.EmailField(source="president.email", read_only=True)
    members_count = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = Club
        fields = (
            "id",
            "name",
            "category",
            "description",
            "president",
            "president_email",
            "logo",
            "members_count",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields


class ClubDetailSerializer(ClubListSerializer):
    pinned_announcements = serializers.SerializerMethodField()
    my_membership = serializers.SerializerMethodField()

    class Meta(ClubListSerializer.Meta):
        fields = (
            *ClubListSerializer.Meta.fields,
            "pinned_announcements",
            "my_membership",
        )
        read_only_fields = fields

    def get_pinned_announcements(self, obj: Club) -> list[dict[str, object]]:
        prefetched = getattr(obj, "prefetched_pinned_announcements", None)
        if prefetched is not None:
            items = prefetched[:3]
        else:
            items = list(
                obj.announcements.active().filter(is_pinned=True).select_related("author")[:3]
            )
        return ClubAnnouncementNestedSerializer(items, many=True, context=self.context).data

    def get_my_membership(self, obj: Club) -> dict[str, object] | None:
        prefetched = getattr(obj, "caller_memberships", None)
        if prefetched is not None:
            membership = prefetched[0] if prefetched else None
        else:
            request = self.context.get("request")
            user = getattr(request, "user", None)
            if user is None or not user.is_authenticated:
                return None
            membership = obj.memberships.active().filter(user=user).first()
        if membership is None:
            return None
        return {
            "id": membership.pk,
            "status": membership.status,
            "role": membership.role,
        }


class ClubCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Club
        fields = ("name", "category", "description", "logo")

    def validate_name(self, value: str) -> str:
        cleaned = value.strip()
        if Club.objects.active().filter(name__iexact=cleaned).exists():
            raise serializers.ValidationError(_("A club with this name already exists"))
        return cleaned


class ClubUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Club
        fields = ("name", "category", "description", "logo")

    def validate_name(self, value: str) -> str:
        cleaned = value.strip()
        qs = Club.objects.active().filter(name__iexact=cleaned)
        if self.instance is not None:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError(_("A club with this name already exists"))
        return cleaned


class MembershipListSerializer(serializers.ModelSerializer):
    user = ClubUserSummarySerializer(read_only=True)
    club = ClubSummarySerializer(read_only=True)
    user_email = serializers.EmailField(source="user.email", read_only=True)
    user_full_name = serializers.SerializerMethodField()
    club_name = serializers.CharField(source="club.name", read_only=True)

    class Meta:
        model = Membership
        fields = (
            "id",
            "club",
            "club_name",
            "user",
            "user_full_name",
            "user_email",
            "status",
            "role",
            "joined_at",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def get_user_full_name(self, obj: Membership) -> str:
        return f"{obj.user.first_name} {obj.user.last_name}".strip() or obj.user.email


class MembershipDetailSerializer(MembershipListSerializer):
    reapply_available_at = serializers.DateTimeField(read_only=True)

    class Meta(MembershipListSerializer.Meta):
        fields = (
            *MembershipListSerializer.Meta.fields,
            "reapply_available_at",
        )
        read_only_fields = fields


class JoinClubSerializer(serializers.Serializer):
    note = serializers.CharField(max_length=255, required=False, allow_blank=True)


class MembershipDecisionSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=255, required=False, allow_blank=True)


class TransferPresidencySerializer(serializers.Serializer):
    user_id = serializers.IntegerField()


class ChangeRoleSerializer(serializers.Serializer):
    # the president changes through transfer_presidency, so only these two
    role = serializers.ChoiceField(
        choices=[
            (role.value, role.label)
            for role in (Membership.Role.OFFICER, Membership.Role.MEMBER)
        ]
    )


class ClubAnnouncementListSerializer(serializers.ModelSerializer):
    author = ClubUserSummarySerializer(read_only=True)
    club = ClubSummarySerializer(read_only=True)
    author_email = serializers.EmailField(source="author.email", read_only=True)

    class Meta:
        model = ClubAnnouncement
        fields = (
            "id",
            "club",
            "title",
            "author",
            "author_email",
            "body",
            "is_pinned",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields


class ClubAnnouncementDetailSerializer(ClubAnnouncementListSerializer):
    pass


class ClubAnnouncementCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = ClubAnnouncement
        fields = ("club", "title", "body", "is_pinned")

    def validate_club(self, club: Club) -> Club:
        if club.deleted_at is not None:
            raise serializers.ValidationError(_("This club doesn't exist."))
        return club


class ClubAnnouncementUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = ClubAnnouncement
        fields = ("title", "body", "is_pinned")
