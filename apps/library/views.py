from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import QuerySet
from django.http import FileResponse, Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render

from apps.tutoring.models import Subject

from .forms import ResourceForm
from .models import Resource
from .permissions import can_manage, can_upload


def _active_resources() -> QuerySet[Resource]:
    """Resources that are not soft-deleted."""
    return Resource.objects.active()


def _get_managed_resource(request: HttpRequest, pk: int) -> Resource:
    """Return the resource only if the current user uploaded it or is an admin."""
    resource = get_object_or_404(_active_resources(), pk=pk)
    if not can_manage(request.user, resource):
        raise PermissionDenied
    return resource


@login_required
def resource_list(request: HttpRequest) -> HttpResponse:
    resources = _active_resources().select_related("subject", "uploader")

    query = request.GET.get("q", "").strip()
    subject_id = request.GET.get("subject", "")
    resource_type = request.GET.get("type", "")

    if query:
        resources = resources.filter(title__icontains=query)
    if subject_id.isdigit():
        resources = resources.filter(subject_id=int(subject_id))
    if resource_type:
        resources = resources.filter(resource_type=resource_type)

    context = {
        "resources": resources,
        "subjects": Subject.objects.active(),
        "resource_types": Resource.ResourceType.choices,
        "query": query,
        "selected_subject": subject_id,
        "selected_type": resource_type,
        "can_upload": can_upload(request.user),
    }
    return render(request, "library/resource_list.html", context)


@login_required
def resource_detail(request: HttpRequest, pk: int) -> HttpResponse:
    resource = get_object_or_404(_active_resources(), pk=pk)
    context = {"resource": resource, "can_manage": can_manage(request.user, resource)}
    return render(request, "library/resource_detail.html", context)


@login_required
def resource_create(request: HttpRequest) -> HttpResponse:
    if not can_upload(request.user):
        raise PermissionDenied
    if request.method == "POST":
        form = ResourceForm(request.POST, request.FILES)
        if form.is_valid():
            resource = form.save(commit=False)
            resource.uploader = request.user
            resource.save()
            messages.success(request, "Resource uploaded.")
            return redirect("library:resource_detail", pk=resource.pk)
    else:
        form = ResourceForm()
    context = {"form": form, "page_title": "Upload resource"}
    return render(request, "library/resource_form.html", context)


@login_required
def resource_update(request: HttpRequest, pk: int) -> HttpResponse:
    resource = _get_managed_resource(request, pk)
    if request.method == "POST":
        form = ResourceForm(request.POST, request.FILES, instance=resource)
        if form.is_valid():
            form.save()
            messages.success(request, "Resource updated.")
            return redirect("library:resource_detail", pk=resource.pk)
    else:
        form = ResourceForm(instance=resource)
    context = {"form": form, "page_title": "Edit resource"}
    return render(request, "library/resource_form.html", context)


@login_required
def resource_delete(request: HttpRequest, pk: int) -> HttpResponse:
    resource = _get_managed_resource(request, pk)
    if request.method == "POST":
        resource.soft_delete()
        messages.success(request, "Resource deleted.")
        return redirect("library:list")
    return render(request, "library/resource_confirm_delete.html", {"resource": resource})


@login_required
def resource_download(request: HttpRequest, pk: int) -> FileResponse:
    resource = get_object_or_404(_active_resources(), pk=pk)
    try:
        file_handle = resource.file.open("rb")
    except FileNotFoundError:
        raise Http404("File not found.")
    return FileResponse(file_handle, as_attachment=True)
