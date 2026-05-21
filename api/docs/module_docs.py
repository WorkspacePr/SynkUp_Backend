"""
Module API Documentation
Using drf-spectacular for OpenAPI schema generation.
"""

from drf_spectacular.utils import extend_schema, OpenApiResponse, OpenApiParameter
from rest_framework import serializers


# ============================================================
# INLINE SERIALIZERS (for schema only — no separate file needed)
# ============================================================

class ModuleStatusResponseSerializer(serializers.Serializer):
    message = serializers.CharField()
    module_id = serializers.IntegerField()
    is_active = serializers.BooleanField()
    organizations_affected = serializers.IntegerField(required=False)


class ModuleActionRequestSerializer(serializers.Serializer):
    reason = serializers.CharField(help_text="Mandatory reason for this action")


class ModuleRolloutRequestSerializer(serializers.Serializer):
    strategy = serializers.ChoiceField(
        choices=["all_tenants", "selected_tenants", "tier_based"],
        help_text="Rollout strategy"
    )
    org_ids = serializers.ListField(
        child=serializers.IntegerField(),
        required=False,
        help_text="Required when strategy is 'selected_tenants'"
    )
    plan_names = serializers.ListField(
        child=serializers.CharField(),
        required=False,
        help_text="Required when strategy is 'tier_based'"
    )
    beta = serializers.BooleanField(
        required=False,
        default=False,
        help_text="Tag this rollout as beta"
    )
    reason = serializers.CharField(help_text="Reason for rollout")


class ModuleRolloutResponseSerializer(serializers.Serializer):
    message = serializers.CharField()
    module_id = serializers.IntegerField()
    strategy = serializers.CharField()
    beta = serializers.BooleanField()
    organizations_enabled = serializers.IntegerField()
    organizations_already_enabled = serializers.IntegerField()


class ModuleAvailabilityItemSerializer(serializers.Serializer):
    module_id = serializers.IntegerField()
    module_name = serializers.CharField()
    description = serializers.CharField(allow_null=True)
    globally_active = serializers.BooleanField()
    in_plan = serializers.BooleanField()
    org_enabled = serializers.BooleanField()
    available = serializers.BooleanField()


class SimpleMessageSerializer(serializers.Serializer):
    message = serializers.CharField()


# ============================================================
# LIST MODULES
# ============================================================

list_modules_docs = extend_schema(
    tags=["System Admin - Modules"],
    summary="List all modules",
    description=(
        "Returns all registered platform modules. "
        "Supports filtering by status and searching by name."
    ),
    parameters=[
        OpenApiParameter(
            name="status",
            description="Filter by status: 'active', 'inactive', or 'all' (default)",
            required=False,
            type=str,
        ),
        OpenApiParameter(
            name="search",
            description="Search by module name",
            required=False,
            type=str,
        ),
    ],
    responses={200: OpenApiResponse(description="List of modules")},
)

# ============================================================
# RETRIEVE MODULE
# ============================================================

retrieve_module_docs = extend_schema(
    tags=["System Admin - Modules"],
    summary="Retrieve a module",
    description="Returns full details for a single module.",
    responses={
        200: OpenApiResponse(description="Module details"),
        404: OpenApiResponse(description="Module not found"),
    },
)

# ============================================================
# CREATE MODULE
# ============================================================

create_module_docs = extend_schema(
    tags=["System Admin - Modules"],
    summary="Create a module",
    description="Registers a new platform module.",
    responses={
        201: OpenApiResponse(description="Module created"),
        400: OpenApiResponse(description="Validation error"),
    },
)

# ============================================================
# UPDATE MODULE
# ============================================================

update_module_docs = extend_schema(
    tags=["System Admin - Modules"],
    summary="Update a module",
    description="Updates module name, description, or other metadata.",
    responses={
        200: OpenApiResponse(description="Module updated"),
        400: OpenApiResponse(description="Validation error"),
        404: OpenApiResponse(description="Module not found"),
    },
)

# ============================================================
# DELETE MODULE
# ============================================================

delete_module_docs = extend_schema(
    tags=["System Admin - Modules"],
    summary="Delete a module",
    description=(
        "Deletes a module from the registry. "
        "Only allowed if no organizations have it enabled."
    ),
    responses={
        200: SimpleMessageSerializer,
        400: OpenApiResponse(description="Module still in use"),
        404: OpenApiResponse(description="Module not found"),
    },
)

# ============================================================
# ACTIVATE MODULE
# ============================================================

activate_module_docs = extend_schema(
    tags=["System Admin - Modules"],
    summary="Activate a module",
    description=(
        "Sets the module to active. "
        "Does not automatically re-enable the module for organizations — "
        "each org must opt back in individually."
    ),
    request=ModuleActionRequestSerializer,
    responses={
        200: ModuleStatusResponseSerializer,
        400: OpenApiResponse(description="Module already active"),
        404: OpenApiResponse(description="Module not found"),
    },
)

# ============================================================
# DEACTIVATE MODULE
# ============================================================

deactivate_module_docs = extend_schema(
    tags=["System Admin - Modules"],
    summary="Deactivate a module",
    description=(
        "Sets the module to inactive and disables it for all organizations "
        "that currently have it enabled."
    ),
    request=ModuleActionRequestSerializer,
    responses={
        200: ModuleStatusResponseSerializer,
        400: OpenApiResponse(description="Module already inactive"),
        404: OpenApiResponse(description="Module not found"),
    },
)

# ============================================================
# EMERGENCY SUSPEND
# ============================================================

emergency_suspend_docs = extend_schema(
    tags=["System Admin - Modules"],
    summary="Emergency suspend a module",
    description=(
        "Immediately disables a module platform-wide. "
        "Use during incidents or instability. "
        "Forces is_enabled=False on ALL organization records for this module, "
        "even those that were already individually disabled."
    ),
    request=ModuleActionRequestSerializer,
    responses={
        200: ModuleStatusResponseSerializer,
        404: OpenApiResponse(description="Module not found"),
    },
)

# ============================================================
# ROLLOUT
# ============================================================

rollout_module_docs = extend_schema(
    tags=["System Admin - Modules"],
    summary="Roll out a module",
    description=(
        "Enables a module for organizations based on a rollout strategy:\n\n"
        "- **all_tenants**: Enable for every non-deleted organization\n"
        "- **selected_tenants**: Enable for specific org IDs (`org_ids` required)\n"
        "- **tier_based**: Enable for orgs on specific plans (`plan_names` required)\n\n"
        "Module must be active before rollout."
    ),
    request=ModuleRolloutRequestSerializer,
    responses={
        200: ModuleRolloutResponseSerializer,
        400: OpenApiResponse(description="Invalid strategy or module inactive"),
        404: OpenApiResponse(description="Module not found"),
    },
)

# ============================================================
# MODULE AVAILABILITY (PER ORG)
# ============================================================

availability_docs = extend_schema(
    tags=["System Admin - Modules"],
    summary="Get module availability for an organization",
    description=(
        "Returns availability status for every registered module "
        "for a given organization.\n\n"
        "A module is **available** only when all three conditions are met:\n"
        "1. Module is globally active\n"
        "2. Module is included in the org's subscription plan\n"
        "3. Module is explicitly enabled for the org"
    ),
    parameters=[
        OpenApiParameter(
            name="organization_id",
            description="ID of the organization to check",
            required=True,
            type=int,
            location=OpenApiParameter.QUERY,
        )
    ],
    responses={
        200: ModuleAvailabilityItemSerializer(many=True),
        400: OpenApiResponse(description="organization_id is required"),
        404: OpenApiResponse(description="Organization not found"),
    },
)