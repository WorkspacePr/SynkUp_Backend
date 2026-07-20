"""
Tenant Unit API Documentation
Using drf-spectacular for OpenAPI schema generation.
"""

from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import serializers

from api.serializers import (
    UnitDeleteSerializer,
    TenantAuditLogSerializer,
    UnitAdminAssignmentSerializer,
    UnitAdminBulkSerializer,
    UnitAdminCandidateSerializer,
    UnitArchiveSerializer,
    UnitAudienceListItemSerializer,
    UnitBulkUserAssignSerializer,
    UnitBulkUserMoveSerializer,
    UnitCreateUpdateSerializer,
    UnitDetailSerializer,
    UnitListItemSerializer,
    UnitRestoreSerializer,
    UnitUserListItemSerializer,
)


class UnitSummaryCardsSerializer(serializers.Serializer):
    totalUnits = serializers.IntegerField()
    activeUnits = serializers.IntegerField()
    draftUnits = serializers.IntegerField()
    archivedUnits = serializers.IntegerField()


class EmptyStateSerializer(serializers.Serializer):
    code = serializers.CharField()
    title = serializers.CharField()
    message = serializers.CharField()


class PaginationMetaSerializer(serializers.Serializer):
    page = serializers.IntegerField()
    pageSize = serializers.IntegerField()
    total = serializers.IntegerField()
    totalPages = serializers.IntegerField()
    hasNext = serializers.BooleanField()
    hasPrevious = serializers.BooleanField()


class PlanUpgradePromptSerializer(serializers.Serializer):
    show = serializers.BooleanField()
    variant = serializers.CharField()


class UnitPlanUsageSerializer(serializers.Serializer):
    units_used = serializers.IntegerField()
    unit_limit = serializers.IntegerField()
    creation_blocked = serializers.BooleanField()
    upgrade_prompt = PlanUpgradePromptSerializer()
    subscription_status = serializers.CharField(allow_null=True)


class UnitListMetaSerializer(serializers.Serializer):
    pagination = PaginationMetaSerializer()
    filters = serializers.JSONField()
    emptyState = EmptyStateSerializer(allow_null=True, required=False)
    query = serializers.JSONField(required=False)


class UnitListResponseSerializer(serializers.Serializer):
    data = UnitListItemSerializer(many=True)
    meta = UnitListMetaSerializer()
    planUsage = UnitPlanUsageSerializer()


class UnitOverviewDataSerializer(serializers.Serializer):
    summaryCards = UnitSummaryCardsSerializer()
    featuredUnits = UnitListItemSerializer(many=True)


class UnitOverviewResponseSerializer(serializers.Serializer):
    data = UnitOverviewDataSerializer()
    meta = serializers.JSONField()
    planUsage = UnitPlanUsageSerializer()


class UnitDetailResponseSerializer(serializers.Serializer):
    data = UnitDetailSerializer()


class UnitAdminListResponseSerializer(serializers.Serializer):
    data = serializers.ListField(child=serializers.JSONField())
    meta = serializers.JSONField(required=False)


class UnitAdminCandidatesResponseSerializer(serializers.Serializer):
    data = UnitAdminCandidateSerializer(many=True)
    meta = serializers.JSONField()


class UnitAudienceListResponseSerializer(serializers.Serializer):
    data = UnitAudienceListItemSerializer(many=True)
    meta = serializers.JSONField()


class UnitUserListResponseSerializer(serializers.Serializer):
    data = UnitUserListItemSerializer(many=True)
    meta = serializers.JSONField()


class UnitAuditLogListResponseSerializer(serializers.Serializer):
    data = TenantAuditLogSerializer(many=True)
    meta = serializers.JSONField()


class UnitReportExportResponseDataSerializer(serializers.Serializer):
    jobId = serializers.CharField()
    status = serializers.CharField()
    reportType = serializers.CharField()
    unitId = serializers.IntegerField()


class UnitReportExportResponseSerializer(serializers.Serializer):
    data = UnitReportExportResponseDataSerializer()


class BulkOperationMetaSerializer(serializers.Serializer):
    requested = serializers.IntegerField()
    succeeded = serializers.IntegerField()
    failed = serializers.IntegerField()
    partialSuccess = serializers.BooleanField()


class BulkOperationResponseSerializer(serializers.Serializer):
    data = serializers.ListField(child=serializers.JSONField())
    meta = BulkOperationMetaSerializer()
    warnings = serializers.ListField(child=serializers.JSONField(), required=False)


list_units_docs = extend_schema(
    tags=["Tenant - Units"],
    summary="List units",
    description=(
        "Returns the paginated tenant-scoped units list used by the Unit list screen. "
        "Supports search, filtering, sorting, empty-state metadata, and plan usage context."
    ),
    responses={200: UnitListResponseSerializer},
)


overview_units_docs = extend_schema(
    tags=["Tenant - Units"],
    summary="Get unit overview",
    description=(
        "Returns summary cards and featured unit cards for the Unit overview screen, "
        "including plan usage information."
    ),
    responses={200: UnitOverviewResponseSerializer},
)


retrieve_unit_docs = extend_schema(
    tags=["Tenant - Units"],
    summary="Retrieve unit details",
    description=(
        "Returns the aggregated unit detail payload used by the Unit detail screen, "
        "including warnings, restrictions, admin assignments, preview data, and action availability."
    ),
    responses={200: UnitDetailResponseSerializer},
)


create_unit_docs = extend_schema(
    tags=["Tenant - Units"],
    summary="Create unit",
    description=(
        "Creates a new tenant unit, optionally assigns initial unit admins, "
        "and enforces plan, role, and governance constraints."
    ),
    request=UnitCreateUpdateSerializer,
    responses={
        201: UnitDetailResponseSerializer,
        400: OpenApiResponse(description="Validation error"),
        403: OpenApiResponse(description="Access denied or plan restriction"),
    },
)


update_unit_docs = extend_schema(
    tags=["Tenant - Units"],
    summary="Update unit",
    description=(
        "Updates unit metadata, lifecycle-compatible status, and optional unit admin assignments. "
        "Uses optimistic concurrency when `last_updated_at` is supplied."
    ),
    request=UnitCreateUpdateSerializer,
    responses={
        200: UnitDetailResponseSerializer,
        400: OpenApiResponse(description="Validation error"),
        403: OpenApiResponse(description="Access denied"),
        409: OpenApiResponse(description="Conflict or archive endpoint required"),
    },
)


archive_unit_docs = extend_schema(
    tags=["Tenant - Units"],
    summary="Archive unit",
    description=(
        "Archives a unit after explicit confirmation and reason capture. "
        "Archiving is blocked when the unit still has active dependent records."
    ),
    request=UnitArchiveSerializer,
    responses={
        200: UnitDetailResponseSerializer,
        400: OpenApiResponse(description="Validation error"),
        403: OpenApiResponse(description="Access denied"),
        409: OpenApiResponse(description="Archive blocked or conflict"),
    },
)


restore_unit_docs = extend_schema(
    tags=["Tenant - Units"],
    summary="Restore unit",
    description="Restores an archived unit back into an active lifecycle state after explicit confirmation.",
    request=UnitRestoreSerializer,
    responses={
        200: UnitDetailResponseSerializer,
        400: OpenApiResponse(description="Validation error"),
        403: OpenApiResponse(description="Access denied"),
        409: OpenApiResponse(description="Conflict or invalid lifecycle state"),
    },
)


delete_unit_docs = extend_schema(
    tags=["Tenant - Units"],
    summary="Delete archived unit",
    description=(
        "Permanently deletes a unit only after it has already been archived. "
        "Direct deletion of active or draft units is not allowed."
    ),
    request=UnitDeleteSerializer,
    responses={
        200: OpenApiResponse(description="Archived unit deleted successfully"),
        400: OpenApiResponse(description="Validation error"),
        403: OpenApiResponse(description="Access denied"),
        409: OpenApiResponse(description="Unit must be archived first"),
    },
)


list_unit_admins_docs = extend_schema(
    tags=["Tenant - Units"],
    summary="List assigned unit admins",
    description="Returns the current assigned unit admins for a unit, including admin summary details and empty-state metadata.",
    responses={200: UnitAdminListResponseSerializer},
)


list_unit_admin_candidates_docs = extend_schema(
    tags=["Tenant - Units"],
    summary="List assignable unit admin candidates",
    description=(
        "Returns a searchable, paginated picker list of tenant users who can be assigned as unit admins. "
        "Includes current unit scope, current role summary, status, and eligible roles."
    ),
    responses={200: UnitAdminCandidatesResponseSerializer},
)


assign_unit_admin_docs = extend_schema(
    tags=["Tenant - Units"],
    summary="Assign unit admin",
    description="Assigns a user as a unit admin for the target unit.",
    request=UnitAdminAssignmentSerializer,
    responses={
        200: UnitAdminListResponseSerializer,
        400: OpenApiResponse(description="Validation error"),
        403: OpenApiResponse(description="Access denied"),
    },
)


remove_unit_admin_docs = extend_schema(
    tags=["Tenant - Units"],
    summary="Remove unit admin",
    description="Removes a user from the unit admin assignments for the target unit.",
    request=UnitAdminAssignmentSerializer,
    responses={
        200: UnitAdminListResponseSerializer,
        400: OpenApiResponse(description="Validation error"),
        403: OpenApiResponse(description="Access denied"),
        404: OpenApiResponse(description="Unit admin not found"),
    },
)


reassign_unit_admin_docs = extend_schema(
    tags=["Tenant - Units"],
    summary="Reassign unit admin",
    description="Reassigns unit admin ownership by removing one user and assigning another user within the same request.",
    request=serializers.Serializer,
    responses={
        200: UnitAdminListResponseSerializer,
        400: OpenApiResponse(description="Validation error"),
        403: OpenApiResponse(description="Access denied"),
    },
)


list_unit_audiences_docs = extend_schema(
    tags=["Tenant - Units"],
    summary="List audiences in a unit",
    description="Returns the paginated audiences visible within the target unit, including search, filter, and empty-state metadata.",
    responses={200: UnitAudienceListResponseSerializer},
)


list_unit_users_docs = extend_schema(
    tags=["Tenant - Units"],
    summary="List users in a unit",
    description="Returns the paginated users assigned to the target unit, including bulk-selection readiness and empty-state metadata.",
    responses={200: UnitUserListResponseSerializer},
)


list_unit_audit_logs_docs = extend_schema(
    tags=["Tenant - Units"],
    summary="List unit audit logs",
    description="Returns the paginated unit-scoped audit log feed visible to the current tenant role and scope.",
    responses={200: UnitAuditLogListResponseSerializer},
)


export_unit_report_docs = extend_schema(
    tags=["Tenant - Units"],
    summary="Export unit report",
    description="Queues a unit report export job and returns an async-ready job descriptor.",
    responses={
        202: UnitReportExportResponseSerializer,
        403: OpenApiResponse(description="Access denied"),
    },
)


bulk_assign_unit_users_docs = extend_schema(
    tags=["Tenant - Units"],
    summary="Bulk assign users to unit",
    description="Assigns multiple tenant users into a target unit. Returns per-record results and partial-success metadata where applicable.",
    request=UnitBulkUserAssignSerializer,
    responses={
        200: BulkOperationResponseSerializer,
        400: OpenApiResponse(description="Validation error"),
        403: OpenApiResponse(description="Access denied"),
    },
)


bulk_move_unit_users_docs = extend_schema(
    tags=["Tenant - Units"],
    summary="Bulk move users between units",
    description=(
        "Moves multiple users from one unit to another within the same tenant. "
        "Can also deactivate source-unit audience memberships."
    ),
    request=UnitBulkUserMoveSerializer,
    responses={
        200: BulkOperationResponseSerializer,
        400: OpenApiResponse(description="Validation error"),
        403: OpenApiResponse(description="Access denied"),
        404: OpenApiResponse(description="Unit not found"),
    },
)


bulk_assign_unit_admins_docs = extend_schema(
    tags=["Tenant - Units"],
    summary="Bulk assign unit admins",
    description="Assigns multiple users as unit admins for a target unit.",
    request=UnitAdminBulkSerializer,
    responses={
        200: UnitAdminListResponseSerializer,
        400: OpenApiResponse(description="Validation error"),
        403: OpenApiResponse(description="Access denied"),
    },
)


bulk_remove_unit_admins_docs = extend_schema(
    tags=["Tenant - Units"],
    summary="Bulk remove unit admins",
    description="Removes multiple unit admin assignments from a target unit while respecting admin ownership rules.",
    request=UnitAdminBulkSerializer,
    responses={
        200: UnitAdminListResponseSerializer,
        400: OpenApiResponse(description="Validation error"),
        403: OpenApiResponse(description="Access denied"),
    },
)
