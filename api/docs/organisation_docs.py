from drf_spectacular.utils import extend_schema, OpenApiResponse, OpenApiExample
from api.serializers_docs import (
    OrganizationSerializer,
    SimpleMessageResponse,
)

list_org = extend_schema(
    responses={200: OrganizationSerializer(many=True)}
)

retrieve_org = extend_schema(
    responses={200: OpenApiResponse(description="Organization details")}
)

create_org = extend_schema(
    request=OrganizationSerializer,
    responses={201: SimpleMessageResponse}
)

suspend_org = extend_schema(
    responses={200: SimpleMessageResponse}
)

reactivate_org = extend_schema(
    responses={200: SimpleMessageResponse}
)

delete_org = extend_schema(
    responses={200: SimpleMessageResponse}
)
