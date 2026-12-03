from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from apps.clubs.cache import get_cached_members_count
from apps.clubs.models import Club, ClubAnnouncement, Membership


class ClubSerializer(serializers.ModelSerializer):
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
        read_only_fields = (
            "id",
            "president_email",
            "president",
            "members_count",
            "created_at",
            "updated_at",
        )

    def get_member_count(self, obj: Club) -> int:
        annotated = getattr(obj, "members_count", None)
        if annotated is not None:
            return int(annotated)
        return get_cached_members_count(obj.pk)

    def validate_name(self, value: str) -> str:
        qs = Club.objects.active().filter(name__iexact=value.strip())
        if self.instance is not None:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError(_("A club with this name already exists"))
        return value.strip()


class MembershipSerializer(serializers.ModelSerializer):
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


class TransferPresidencySerializer(serializers.Serializer):
    user_id = serializers.IntegerField()


class ChangeRoleSerializer(serializers.Serializer):
    role = serializers.ChoiceField(
        choices=(
            (Membership.Role.OFFICER, _("Officer")),
            (Membership.Role.MEMBER, _("Member")),
        )
    )


class ClubAnnouncementSerializer(serializers.ModelSerializer):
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
        read_only_fields = ("id", "author", "author_email", "created_at", "updated_at")

    def validate_club(self, club: Club) -> Club:
        if club.deleted_at is not None:
            raise serializers.ValidationError(_("This club doesn't exists."))
        return club
