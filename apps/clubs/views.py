from django.db import transaction
from django.db.models import Count, Q, QuerySet
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.translation import gettext as _
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, status
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.viewsets import GenericViewSet

from apps.abstracts.cache import make_key, params_part
from apps.abstracts.permissions import is_admin
from apps.abstracts.ratelimit import rate_limit
from apps.abstracts.viewsets import SoftDeleteModelViewSet
from apps.clubs.cache import (
    CLUB_LIST_TTL,
    invalidate_club_lists,
    invalidate_members_count,
    safe_cache_get_or_set,
)
from apps.clubs.models import Club, ClubAnnouncement, Membership
from apps.clubs.permissions import (
    IsClubMember,
    IsClubOfficerOrPresident,
    IsClubPresidentOrAdmin,
)
from apps.clubs.serializers import (
    ChangeRoleSerializer,
    ClubAnnouncementSerializer,
    ClubSerializer,
    MembershipSerializer,
    TransferPresidencySerializer,
)
from apps.clubs.tasks import (
    broadcast_announcement,
    notify_applicant_decision,
    notify_president_new_request,
)


class ClubViewSet(SoftDeleteModelViewSet):
    queryset = Club.objects.all()
    serializer_class = ClubSerializer
    permission_classes = (IsAuthenticated,)
    filter_backends = ()

    def get_permissions(self) -> list[BasePermission]:
        if self.action == "pending_requests":
            return [IsClubOfficerOrPresident()]
        if self.action in ("update", "partial_update", "destroy", "transfer_presidency"):
            return [IsClubPresidentOrAdmin()]
        return [IsAuthenticated()]

    def get_queryset(self) -> QuerySet:
        if getattr(self, "swagger_fake_view", False):
            return self.queryset.none()

        clubs = (
            super()
            .get_queryset()
            .select_related("president")
            .annotate(
                members_count=Count(
                    "memberships",
                    filter=Q(
                        memberships__deleted_at__isnull=True,
                        memberships__status=Membership.Status.APPROVED,
                    ),
                ),
            )
            .order_by("name")
        )

        if self.action == "my_clubs":
            return clubs.filter(
                memberships__user=self.request.user,
                memberships__deleted_at__isnull=True,
                memberships__status=Membership.Status.APPROVED,
            ).distinct()
        if self.action == "list":
            query = self.request.query_params.get("q", "").strip()
            category = self.request.query_params.get("category", "").strip()
            if query:
                clubs = clubs.filter(Q(name__icontains=query) | Q(description__icontains=query))
            if category:
                clubs = clubs.filter(category=category)

        return clubs

    @extend_schema(parameters=[OpenApiParameter("q", str), OpenApiParameter("category", str)])
    def list(self, request: Request, *args: object, **kwargs: object) -> Response:
        params = {
            "q": request.query_params.get("q", "").strip(),
            "category": request.query_params.get("category", "").strip(),
            "page": request.query_params.get("page", "1").strip() or "1",
        }
        key = make_key("clubs", "list", params_part(params))
        payload = safe_cache_get_or_set(
            key,
            lambda: super(ClubViewSet, self).list(request, *args, **kwargs).data,
            CLUB_LIST_TTL,
        )
        return Response(payload)

    @rate_limit("user", "10/m")
    def create(self, request: Request, *args: object, **kwargs: object) -> Response:
        return super().create(request, *args, **kwargs)

    @extend_schema(request=None, responses={200: MembershipSerializer, 201: MembershipSerializer})
    @action(detail=True, methods=["post"])
    @rate_limit("user", "5/m")
    @transaction.atomic
    def join(self, request: Request, pk: int | None = None) -> Response:
        club = self.get_object()
        membership = (
            Membership.objects.select_for_update().filter(club=club, user=request.user).first()
        )

        if membership is None:
            membership = Membership.objects.create(club=club, user=request.user)
            membership_id = membership.pk
            transaction.on_commit(lambda: notify_president_new_request.delay(membership_id))
            return Response(MembershipSerializer(membership).data, status=status.HTTP_201_CREATED)

        if membership.deleted_at is not None:
            membership.deleted_at = None
            membership.status = Membership.Status.PENDING
            membership.role = Membership.Role.MEMBER
            membership.joined_at = timezone.now()
            membership.save(
                update_fields=["deleted_at", "status", "role", "joined_at", "updated_at"]
            )
            membership_id = membership.pk
            transaction.on_commit(lambda: notify_president_new_request.delay(membership_id))
            return Response(MembershipSerializer(membership).data, status=status.HTTP_200_OK)

        if membership.can_reapply():
            membership.reapply()
            membership_id = membership.pk
            transaction.on_commit(lambda: notify_president_new_request.delay(membership_id))
            return Response(MembershipSerializer(membership).data, status=status.HTTP_200_OK)

        if membership.status == Membership.Status.REJECTED:
            available_at = date_format(membership.reapply_available_at, "DATE_FORMAT")
            raise ValidationError(
                {
                    "detail": _("Your request was rejected. You can apply again after %(date)s.")
                    % {"date": available_at},
                },
            )
        raise ValidationError({"detail": _("You have already requested or joined this club.")})

    @transaction.atomic
    def perform_create(self, serializer: ClubSerializer) -> None:
        club = serializer.save(president=self.request.user)
        Membership.objects.create(
            club=club,
            user=self.request.user,
            status=Membership.Status.APPROVED,
            role=Membership.Role.PRESIDENT,
        )
        invalidate_club_lists()
        invalidate_members_count(club.pk)

    @transaction.atomic
    def perform_update(self, serializer: ClubSerializer) -> None:
        super().perform_update(serializer)
        invalidate_club_lists()

    @transaction.atomic
    def perform_destroy(self, instance: Club) -> None:
        club_id = instance.pk
        instance.soft_delete()
        instance.memberships.active().update(deleted_at=timezone.now())
        instance.announcements.active().update(deleted_at=timezone.now())
        invalidate_club_lists()
        invalidate_members_count(club_id)

    @extend_schema(request=None, responses={200: MembershipSerializer})
    @action(detail=True, methods=["post"])
    @rate_limit("user", "5/m")
    @transaction.atomic
    def leave(self, request: Request, pk: int | None = None) -> Response:
        club = self.get_object()
        membership = get_object_or_404(
            Membership.objects.active().select_for_update(),
            club=club,
            user=request.user,
            status=Membership.Status.APPROVED,
        )
        if club.president_id == request.user.pk or membership.role == Membership.Role.PRESIDENT:
            raise ValidationError(
                {"detail": _("You must transfer club presidency before leaving.")},
            )

        membership.status = Membership.Status.LEFT
        membership.role = Membership.Role.MEMBER
        membership.save(update_fields=["status", "role", "updated_at"])
        invalidate_members_count(club.pk)
        invalidate_club_lists()
        return Response(MembershipSerializer(membership).data)

    @extend_schema(responses=MembershipSerializer(many=True))
    @action(detail=True, methods=["get"])
    def members(self, request: Request, pk: int | None = None) -> Response:
        club = self.get_object()
        members = (
            club.memberships.active()
            .filter(status=Membership.Status.APPROVED)
            .select_related("user", "club")
        )
        return self._paginated(members, MembershipSerializer)

    @extend_schema(responses=MembershipSerializer(many=True))
    @action(detail=True, methods=["get"])
    def pending_requests(self, request: Request, pk: int | None = None) -> Response:
        club = self.get_object()
        pending = (
            club.memberships.active()
            .filter(status=Membership.Status.PENDING)
            .select_related("user", "club")
        )
        return self._paginated(pending, MembershipSerializer)

    @extend_schema(request=TransferPresidencySerializer, responses=ClubSerializer)
    @action(detail=True, methods=["post"])
    @transaction.atomic
    def transfer_presidency(self, request: Request, pk: int | None = None) -> Response:
        club = Club.objects.active().select_for_update().get(pk=self.get_object().pk)
        serializer = TransferPresidencySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        new_president_id = serializer.validated_data["user_id"]

        if new_president_id == club.president_id:
            raise ValidationError({"detail": _("This user is already the club president.")})

        target_membership = (
            Membership.objects.active()
            .select_for_update()
            .filter(
                club=club,
                user_id=new_president_id,
                status=Membership.Status.APPROVED,
            )
            .first()
        )
        if target_membership is None:
            raise ValidationError(
                {"detail": _("Presidency can only be transferred to an approved club member.")},
            )

        old_president_membership = (
            Membership.objects.active()
            .select_for_update()
            .filter(club=club, user_id=club.president_id, status=Membership.Status.APPROVED)
            .first()
        )
        if old_president_membership is not None:
            old_president_membership.role = Membership.Role.MEMBER
            old_president_membership.save(update_fields=["role", "updated_at"])

        target_membership.role = Membership.Role.PRESIDENT
        target_membership.save(update_fields=["role", "updated_at"])

        club.president_id = new_president_id
        club.save(update_fields=["president", "updated_at"])
        invalidate_club_lists()

        return Response(ClubSerializer(self.get_queryset().get(pk=club.pk)).data)

    @action(detail=False, methods=["get"])
    def my_clubs(self, request: Request) -> Response:
        return super().list(request)

    def _paginated(self, queryset: QuerySet, serializer_class: type) -> Response:
        page = self.paginate_queryset(queryset)
        serializer = serializer_class(
            page if page is not None else queryset,
            many=True,
            context=self.get_serializer_context(),
        )
        return (
            self.get_paginated_response(serializer.data)
            if page is not None
            else Response(serializer.data)
        )


class MembershipViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.DestroyModelMixin,
    GenericViewSet,
):
    queryset = Membership.objects.all()
    serializer_class = MembershipSerializer
    permission_classes = (IsAuthenticated,)
    filter_backends = ()

    def get_permissions(self) -> list[BasePermission]:
        if self.action in ("approve", "reject"):
            return [IsClubOfficerOrPresident()]
        if self.action in ("destroy", "change_role"):
            return [IsClubPresidentOrAdmin()]
        return [IsAuthenticated()]

    def get_queryset(self) -> QuerySet:
        if getattr(self, "swagger_fake_view", False):
            return self.queryset.none()

        queryset = (
            self.queryset.active()
            .filter(club__in=Club.objects.active())
            .select_related("club", "user")
        )
        if is_admin(self.request.user):
            return queryset

        managed_club_ids = (
            Membership.objects.active()
            .filter(
                user=self.request.user,
                status=Membership.Status.APPROVED,
                role__in=(Membership.Role.PRESIDENT, Membership.Role.OFFICER),
            )
            .values_list("club_id", flat=True)
        )

        return queryset.filter(
            Q(user=self.request.user) | Q(club_id__in=managed_club_ids),
        ).distinct()

    @transaction.atomic
    def perform_destroy(self, instance: Membership) -> None:
        if (
            instance.role == Membership.Role.PRESIDENT
            or instance.club.president_id == instance.user_id
        ):
            raise ValidationError(
                {"detail": _("The club president cannot be kicked. Transfer presidency first.")},
            )
        club_id = instance.club_id
        instance.soft_delete()
        invalidate_members_count(club_id)
        invalidate_club_lists()

    @extend_schema(request=None, responses=MembershipSerializer)
    @action(detail=True, methods=["post"])
    @transaction.atomic
    def approve(self, request: Request, pk: int | None = None) -> Response:
        membership = Membership.objects.active().select_for_update().get(pk=self.get_object().pk)
        if membership.status != Membership.Status.PENDING:
            raise ValidationError({"detail": _("This request was already handled.")})

        membership.status = Membership.Status.APPROVED
        membership.role = Membership.Role.MEMBER
        membership.joined_at = timezone.now()
        membership.save(update_fields=["status", "role", "joined_at", "updated_at"])
        invalidate_members_count(membership.club_id)
        invalidate_club_lists()
        membership_id = membership.pk
        transaction.on_commit(lambda: notify_applicant_decision.delay(membership_id))
        return Response(MembershipSerializer(membership).data)

    @extend_schema(request=None, responses=MembershipSerializer)
    @action(detail=True, methods=["post"])
    @transaction.atomic
    def reject(self, request: Request, pk: int | None = None) -> Response:
        membership = Membership.objects.active().select_for_update().get(pk=self.get_object().pk)
        if membership.status != Membership.Status.PENDING:
            raise ValidationError({"detail": _("This request was already handled.")})

        membership.status = Membership.Status.REJECTED
        membership.save(update_fields=["status", "updated_at"])
        membership_id = membership.pk
        transaction.on_commit(lambda: notify_applicant_decision.delay(membership_id))
        return Response(MembershipSerializer(membership).data)

    @extend_schema(request=ChangeRoleSerializer, responses=MembershipSerializer)
    @action(detail=True, methods=["post"])
    @transaction.atomic
    def change_role(self, request: Request, pk: int | None = None) -> Response:
        membership = Membership.objects.active().select_for_update().get(pk=self.get_object().pk)
        if membership.status != Membership.Status.APPROVED:
            raise ValidationError(
                {"detail": _("Only approved members can have their role changed.")},
            )
        if (
            membership.role == Membership.Role.PRESIDENT
            or membership.club.president_id == membership.user_id
        ):
            raise ValidationError(
                {"detail": _("Use transfer_presidency to change the club president.")},
            )

        serializer = ChangeRoleSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        membership.role = serializer.validated_data["role"]
        membership.save(update_fields=["role", "updated_at"])
        return Response(MembershipSerializer(membership).data)


class ClubAnnouncementViewSet(SoftDeleteModelViewSet):
    queryset = ClubAnnouncement.objects.all()
    serializer_class = ClubAnnouncementSerializer
    permission_classes = (IsClubMember,)
    filter_backends = ()

    def get_queryset(self) -> QuerySet:
        if getattr(self, "swagger_fake_view", False):
            return self.queryset.none()

        queryset = (
            super()
            .get_queryset()
            .filter(club__in=Club.objects.active())
            .select_related("club", "author")
        )

        club_id = self.request.query_params.get("club", "").strip()
        if club_id:
            if not club_id.isdigit():
                return queryset.none()
            queryset = queryset.filter(club_id=int(club_id))

        if is_admin(self.request.user):
            return queryset

        approved_club_ids = (
            Membership.objects.active()
            .filter(
                user=self.request.user,
                status=Membership.Status.APPROVED,
            )
            .values_list("club_id", flat=True)
        )
        return queryset.filter(club_id__in=approved_club_ids)

    @extend_schema(parameters=[OpenApiParameter("club", int)])
    def list(self, request: Request, *args: object, **kwargs: object) -> Response:
        return super().list(request, *args, **kwargs)

    @rate_limit("user", "10/m")
    def create(self, request: Request, *args: object, **kwargs: object) -> Response:
        return super().create(request, *args, **kwargs)

    @transaction.atomic
    def perform_create(self, serializer: ClubAnnouncementSerializer) -> None:
        club = serializer.validated_data["club"]
        is_leader = (
            is_admin(self.request.user)
            or Membership.objects.active()
            .filter(
                club=club,
                user=self.request.user,
                status=Membership.Status.APPROVED,
                role__in=(Membership.Role.PRESIDENT, Membership.Role.OFFICER),
            )
            .exists()
        )
        if not is_leader:
            raise PermissionDenied(_("Permission denied"))
        announcement = serializer.save(author=self.request.user)
        announcement_id = announcement.pk
        transaction.on_commit(lambda: broadcast_announcement.delay(announcement_id))
