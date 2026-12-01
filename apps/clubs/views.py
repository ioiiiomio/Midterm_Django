from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.formats import date_format
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from .forms import ClubForm
from .models import Club, Membership


def club_list(request: HttpRequest) -> HttpResponse:
    """All clubs with search by name/description and filter by category."""
    query = request.GET.get("q", "")
    category = request.GET.get("category", "")

    clubs = Club.objects.active().select_related("president").order_by("name")

    if query:
        clubs = clubs.filter(Q(name__icontains=query) | Q(description__icontains=query))
    if category:
        clubs = clubs.filter(category=category)

    return render(
        request,
        "clubs/club_list.html",
        {
            "clubs": clubs,
            "categories": Club.Category.choices,
            "query": query,
            "category": category,
        },
    )


def club_detail(request: HttpRequest, pk: int) -> HttpResponse:
    """One club: info, approved members, and pending requests for the president."""
    club = get_object_or_404(Club.objects.active().select_related("president"), pk=pk)
    members = club.memberships.filter(status=Membership.Status.APPROVED).select_related("user")
    pending_requests = (
        club.memberships.filter(status=Membership.Status.PENDING).select_related("user")
        if request.user == club.president
        else None
    )

    user_membership = None
    if request.user.is_authenticated:
        user_membership = club.memberships.filter(user=request.user).first()

    return render(
        request,
        "clubs/club_detail.html",
        {
            "club": club,
            "members": members,
            "pending_requests": pending_requests,
            "user_membership": user_membership,
        },
    )


@login_required
def club_create(request: HttpRequest) -> HttpResponse:
    """Create a club. The creator becomes president and an approved member."""
    if request.method == "POST":
        form = ClubForm(request.POST, request.FILES)
        if form.is_valid():
            club = form.save(commit=False)
            club.president = request.user
            club.save()

            Membership.objects.create(
                club=club,
                user=request.user,
                status=Membership.Status.APPROVED,
                role=Membership.Role.PRESIDENT,
            )
            messages.success(request, _("Club created successfully!"))
            return redirect("clubs:detail", pk=club.pk)
    else:
        form = ClubForm()

    return render(
        request,
        "clubs/club_form.html",
        {"form": form, "title": "Create Club"},
    )


@login_required
def club_edit(request: HttpRequest, pk: int) -> HttpResponse:
    """Edit a club. Only the president can do it."""
    club = get_object_or_404(Club.objects.active(), pk=pk)
    if request.user != club.president:
        messages.error(request, _("You do not have the authority to edit club information"))
        return redirect("clubs:detail", pk=club.pk)

    if request.method == "POST":
        form = ClubForm(request.POST, request.FILES, instance=club)
        if form.is_valid():
            form.save()
            messages.success(request, _("Club information updated successfully!"))
            return redirect("clubs:detail", pk=club.pk)
    else:
        form = ClubForm(instance=club)

    return render(
        request,
        "clubs/club_form.html",
        {"form": form, "title": "Edit Club", "club": club},
    )


@login_required
def club_delete(request: HttpRequest, pk: int) -> HttpResponse:
    """Confirm page on GET, delete on POST. Only the president can do it."""
    club = get_object_or_404(Club.objects.active(), pk=pk)
    if request.user != club.president:
        messages.error(request, _("You do not have the authority to delete this club"))
        return redirect("clubs:detail", pk=club.pk)

    if request.method == "POST":
        club.soft_delete()
        messages.success(request, _("Club deleted successfully"))
        return redirect("clubs:list")

    return render(request, "clubs/club_confirm_delete.html", {"club": club})


@login_required
@require_POST
def join_request(request: HttpRequest, pk: int) -> HttpResponse:
    """Send a request to join a club, or ask again after a rejection / leaving."""
    club = get_object_or_404(Club.objects.active(), pk=pk)
    membership = Membership.objects.filter(club=club, user=request.user).first()

    if membership is None:
        Membership.objects.create(club=club, user=request.user)
        messages.success(request, _("Membership request submitted successfully!"))
    elif membership.can_reapply():
        membership.reapply()
        messages.success(request, _("Membership request submitted again."))
    elif membership.status == Membership.Status.REJECTED:
        available_at = date_format(membership.reapply_available_at, "DATE_FORMAT")
        messages.info(
            request,
            _("Your request was rejected. You can apply again after %(date)s.")
            % {"date": available_at},
        )
    else:
        messages.info(request, _("You have already requested or joined this club."))
    return redirect("clubs:detail", pk=club.pk)


@login_required
@require_POST
def manage_request(request: HttpRequest, membership_id: int, action: str) -> HttpResponse:
    """Approve or reject a join request. Only the club president can do it."""
    membership = get_object_or_404(
        Membership.objects.select_related("club", "user"),
        id=membership_id,
        club__deleted_at__isnull=True,
    )
    if request.user != membership.club.president:
        messages.error(request, _("Permission denied"))
        return redirect("clubs:detail", pk=membership.club.pk)
    if membership.status != Membership.Status.PENDING:
        messages.error(request, _("This request was already handled."))
        return redirect("clubs:detail", pk=membership.club.pk)

    email = membership.user.email
    if action == "approve":
        membership.status = Membership.Status.APPROVED
        messages.success(request, _("User %(email)s accepted to the club.") % {"email": email})
    elif action == "reject":
        membership.status = Membership.Status.REJECTED
        messages.info(request, _("Request from %(email)s rejected.") % {"email": email})
    else:
        messages.error(request, _("Unknown action"))
        return redirect("clubs:detail", pk=membership.club.pk)

    membership.save(update_fields=["status", "updated_at"])
    return redirect("clubs:detail", pk=membership.club.pk)
