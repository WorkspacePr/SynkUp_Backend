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
    summary="List organizations",
    description="Returns a paginated list of organizations available to the system administrator view.",
    responses={200: PaginatedOrganizationListResponse}
)

# ------------------------------------------------------------
# Retrieve Single Organization
# ------------------------------------------------------------
retrieve_org = extend_schema(
    tags=["System Admin - Organizations"],
    summary="Retrieve organization details",
    description="Returns the full detail payload for a single organization.",
    responses={200: OrganizationRetrieveResponse}
)

# ------------------------------------------------------------
# Create Organization
# ------------------------------------------------------------
create_org = extend_schema(
    tags=["System Admin - Organizations"],
    summary="Create organization",
    description="Creates a new organization from the supplied system admin payload.",
    request=SystemAdminOrganizationUpsertSerializer,
    responses={201: SimpleMessageResponse}
)

# ------------------------------------------------------------
# Update Organization
# ------------------------------------------------------------
update_org = extend_schema(
    tags=["System Admin - Organizations"],
    summary="Update organization",
    description="Updates an existing organization's profile, settings, or administrative metadata.",
    request=SystemAdminOrganizationUpsertSerializer,
    responses={200: SimpleMessageResponse}
)

# ------------------------------------------------------------
# Suspend Organization
# ------------------------------------------------------------
suspend_org = extend_schema(
    tags=["System Admin - Organizations"],
    summary="Suspend organization",
    description="Suspends an active organization and prevents it from continuing normal access until reactivated.",
    responses={200: SimpleMessageResponse}
)

# ------------------------------------------------------------
# Reactivate Organization
# ------------------------------------------------------------
reactivate_org = extend_schema(
    tags=["System Admin - Organizations"],
    summary="Reactivate organization",
    description="Reactivates a suspended or expired organization so it can resume access.",
    responses={200: SimpleMessageResponse}
)

# ------------------------------------------------------------
# Delete Organization
# ------------------------------------------------------------
delete_org = extend_schema(
    tags=["System Admin - Organizations"],
    summary="Delete organization",
    description="Soft deletes an organization by moving it into a deleted state rather than permanently removing its data.",
    responses={200: SimpleMessageResponse}
)
