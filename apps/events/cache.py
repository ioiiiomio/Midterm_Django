from rest_framework.request import Request

from apps.abstracts.cache import invalidate_prefix, make_localized_key, params_part


def invalidate_events() -> None:
    invalidate_prefix("events:")


def list_key(request: Request) -> str:
    # Pagination contains absolute URLs, so isolate hosts as well as query parameters.
    return make_localized_key(
        "events",
        "list",
        request.build_absolute_uri(request.path),
        params_part(request.query_params),
    )
