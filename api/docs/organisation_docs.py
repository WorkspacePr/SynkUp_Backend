"""
Organization API Documentation
Using drf-spectacular for OpenAPI schema generation.
"""

from drf_spectacular.utils import extend_schema, OpenApiResponse, OpenApiExample
from api.serializers_docs import (
    OrganizationSerializer,
    SimpleMessageResponse,
)

# ------------------------------------------------------------
# List Organizations
# ------------------------------------------------------------
list_org = extend_schema(
    tags=["System Admin - Organizations"],
    responses={200: OrganizationSerializer(many=True)}
)

# ------------------------------------------------------------
# Retrieve Single Organization
# ------------------------------------------------------------
retrieve_org = extend_schema(
    tags=["System Admin - Organizations"],
    responses={200: OpenApiResponse(description="Organization details")}
)

# ------------------------------------------------------------
# Create Organization
# ------------------------------------------------------------
create_org = extend_schema(
    tags=["System Admin - Organizations"],
    request=OrganizationSerializer,
    responses={201: SimpleMessageResponse}
)

# ------------------------------------------------------------
# Update Organization
# ------------------------------------------------------------
update_org = extend_schema(
    tags=["System Admin - Organizations"],
    responses={200: SimpleMessageResponse}
)

# ------------------------------------------------------------
# Suspend Organization
# ------------------------------------------------------------
suspend_org = extend_schema(
    tags=["System Admin - Organizations"],
    responses={200: SimpleMessageResponse}
)

# ------------------------------------------------------------
# Reactivate Organization
# ------------------------------------------------------------
reactivate_org = extend_schema(
    tags=["System Admin - Organizations"],
    responses={200: SimpleMessageResponse}
)

# ------------------------------------------------------------
# Delete Organization
# ------------------------------------------------------------
delete_org = extend_schema(
    tags=["System Admin - Organizations"],
    responses={200: SimpleMessageResponse}
)
