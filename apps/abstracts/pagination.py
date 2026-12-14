from typing import Any

from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response


class CampusPagination(PageNumberPagination):
    """Page-number pagination for every list in the API.

    - 20 rows by default, the client can ask for another size with ?page_size=
    - ?page_size= is capped at 100, so nobody pulls a whole table in one call
    - the answer says how many pages there are and which one this is, so a client
      can draw page buttons without counting
    """

    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100

    def get_paginated_response(self, data: list[dict[str, Any]]) -> Response:
        paginator = self.page.paginator
        return Response(
            {
                "count": paginator.count,
                "total_pages": paginator.num_pages,
                "current_page": self.page.number,
                "page_size": paginator.per_page,
                "next": self.get_next_link(),
                "previous": self.get_previous_link(),
                "results": data,
            }
        )

    def get_paginated_response_schema(self, schema: dict[str, Any]) -> dict[str, Any]:
        url = {"type": "string", "nullable": True, "format": "uri"}
        return {
            "type": "object",
            "required": ["count", "total_pages", "current_page", "page_size", "results"],
            "properties": {
                "count": {"type": "integer", "example": 123},
                "total_pages": {"type": "integer", "example": 7},
                "current_page": {"type": "integer", "example": 2},
                "page_size": {"type": "integer", "example": 20},
                "next": {**url, "example": "http://localhost:8000/api/v1/events/events/?page=3"},
                "previous": {**url, "example": "http://localhost:8000/api/v1/events/events/?page=1"},
                "results": schema,
            },
        }
