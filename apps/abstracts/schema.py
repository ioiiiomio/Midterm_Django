from drf_spectacular.openapi import AutoSchema
from rest_framework.serializers import BaseSerializer

from apps.abstracts.viewsets import WRITE_ACTIONS, ReadWriteSerializerMixin


class CampusAutoSchema(AutoSchema):
    """Swagger for ReadWriteSerializerMixin: create / update take the write
    serializer as the request body and show the "retrieve" serializer as the answer."""

    def get_response_serializers(self) -> type[BaseSerializer] | BaseSerializer | None:
        view = self.view
        if isinstance(view, ReadWriteSerializerMixin) and getattr(view, "action", None) in (
            WRITE_ACTIONS
        ):
            read_serializer_class = view.get_read_serializer_class()
            if read_serializer_class is not None:
                return read_serializer_class
        return super().get_response_serializers()
