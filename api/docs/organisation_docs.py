"""
Organization API Documentation
Using drf-spectacular for OpenAPI schema generation.
"""

from drf_spectacular.utils import extend_schema
from api.serializers_docs import (
    SimpleMessageResponse,
    PaginatedOrganizationListResponse,
    OrganizationRetrieveResponse,
)
from api.serializers import (
    SystemAdminOrganizationUpsertSerializer,
)

# ------------------------------------------------------------
# List Organizations
# ------------------------------------------------------------
list_org = extend_schema(
    tags=["System Admin - Organizations"],
    responses={200: PaginatedOrganizationListResponse}
)

# ------------------------------------------------------------
# Retrieve Single Organization
# ------------------------------------------------------------
retrieve_org = extend_schema(
    tags=["System Admin - Organizations"],
    responses={200: OrganizationRetrieveResponse}
)

# ------------------------------------------------------------
# Create Organization
# ------------------------------------------------------------
create_org = extend_schema(
    tags=["System Admin - Organizations"],
    request=SystemAdminOrganizationUpsertSerializer,
    responses={201: SimpleMessageResponse}
)

# ------------------------------------------------------------
# Update Organization
# ------------------------------------------------------------
update_org = extend_schema(
    tags=["System Admin - Organizations"],
    request=SystemAdminOrganizationUpsertSerializer,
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
