"""
Tenant User API Documentation
Using drf-spectacular for OpenAPI schema generation.
"""

from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import serializers

from api.user_management_serializers import (
    TenantUserBulkAssignAudienceSerializer,
    TenantUserBulkDeactivateSerializer,
    TenantUserBulkSelectionSerializer,
    TenantUserDetailSerializer,
    TenantUserImportConfirmSerializer,
    TenantUserImportPreviewSerializer,
    TenantUserListSerializer,
    TenantUserStatusSerializer,
    TenantUserTransferSerializer,
    TenantUserUpdateSerializer,
    TenantUserWriteSerializer,
    UserAccountSetupSerializer,
)


USER_TAG = "Tenant - User"


class UserUnitDistributionSerializer(serializers.Serializer):
    unit_id = serializers.IntegerField(allow_null=True)
    unit_name = serializers.CharField(allow_null=True)
    user_count = serializers.IntegerField()
    percentage = serializers.FloatField()


class UserOverviewResponseSerializer(serializers.Serializer):
    class PlanUsageSerializer(serializers.Serializer):
        used = serializers.IntegerField()
        limit = serializers.IntegerField(allow_null=True)
        percentage = serializers.FloatField(allow_null=True)
        is_unlimited = serializers.BooleanField()

    total_users = serializers.IntegerField()
    active_users = serializers.IntegerField()
    pending_access = serializers.IntegerField()
    no_email = serializers.IntegerField()
    plan_usage = PlanUsageSerializer()
    # Compatibility fields retained for existing clients.
    total_active_users = serializers.IntegerField()
    new_registrations_this_week = serializers.IntegerField()
    unit_distribution = UserUnitDistributionSerializer(many=True)


class PaginatedUserListResponseSerializer(serializers.Serializer):
    count = serializers.IntegerField()
    next = serializers.URLField(allow_null=True)
    previous = serializers.URLField(allow_null=True)
    results = TenantUserListSerializer(many=True)


class ImportPreviewRowSerializer(serializers.Serializer):
    row_number = serializers.IntegerField()
    full_name = serializers.CharField()
    email = serializers.EmailField(allow_null=True)
    matric_or_staff_id = serializers.CharField()
    unit_name = serializers.CharField()
    unit_id = serializers.IntegerField(allow_null=True)
    audience_names = serializers.ListField(child=serializers.CharField())
    audience_ids = serializers.ListField(child=serializers.IntegerField())
    status = serializers.ChoiceField(choices=("valid", "flagged"))
    reason = serializers.CharField(allow_null=True)


class UserImportPreviewResponseSerializer(serializers.Serializer):
    import_id = serializers.CharField()
    total_rows = serializers.IntegerField()
    valid_count = serializers.IntegerField()
    flagged_count = serializers.IntegerField()
    rows = ImportPreviewRowSerializer(many=True)


class UserImportConfirmResponseSerializer(serializers.Serializer):
    created_count = serializers.IntegerField()
    skipped_count = serializers.IntegerField()
    failed_count = serializers.IntegerField()
    created_users = TenantUserListSerializer(many=True)
    report_url = serializers.URLField(allow_null=True)
    invitation_eligible_count = serializers.IntegerField()
    invitations_queued_count = serializers.IntegerField()
    directory_only_count = serializers.IntegerField()
    existing_account_count = serializers.IntegerField()


class UserTransferResponseSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    full_name = serializers.CharField()
    previous_unit = serializers.JSONField(allow_null=True)
    new_unit = serializers.JSONField()
    audiences_removed = serializers.ListField(child=serializers.JSONField())
    message = serializers.CharField()


class UserStatusResponseSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    status = serializers.ChoiceField(choices=("active", "inactive"))
    activated_at = serializers.DateTimeField(required=False)
    deactivated_at = serializers.DateTimeField(required=False)
    message = serializers.CharField()
    history_preserved = serializers.BooleanField()


class UserReassignmentBlockedResponseSerializer(serializers.Serializer):
    message = serializers.CharField()
    requires_reassignment = serializers.BooleanField()
    admin_scopes = serializers.ListField(child=serializers.JSONField())
    eligible_replacements = serializers.ListField(child=serializers.JSONField())


class UserAuditActorSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField(allow_null=True)


class UserAuditItemSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    action = serializers.CharField()
    actor = UserAuditActorSerializer(allow_null=True)
    timestamp = serializers.DateTimeField()
    reason = serializers.CharField(allow_null=True)
    changes = serializers.JSONField()


class PaginatedUserAuditResponseSerializer(serializers.Serializer):
    count = serializers.IntegerField()
    next = serializers.URLField(allow_null=True)
    previous = serializers.URLField(allow_null=True)
    results = UserAuditItemSerializer(many=True)


class DuplicateConflictSerializer(serializers.Serializer):
    field = serializers.CharField()
    user_id = serializers.IntegerField()
    message = serializers.CharField()


class DuplicateCheckResponseSerializer(serializers.Serializer):
    email_available = serializers.BooleanField()
    matric_or_staff_id_available = serializers.BooleanField()
    conflicts = DuplicateConflictSerializer(many=True)


class UserAccessInvitationSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    status = serializers.CharField()
    delivery_status = serializers.CharField(allow_null=True)
    sent_at = serializers.DateTimeField(allow_null=True)
    expires_at = serializers.DateTimeField(allow_null=True)
    accepted_at = serializers.DateTimeField(allow_null=True)


class UserAccessStatusResponseSerializer(serializers.Serializer):
    access_status = serializers.CharField()
    login_enabled = serializers.BooleanField()
    invitation = UserAccessInvitationSerializer(allow_null=True)


class UserAccountSetupInspectResponseSerializer(serializers.Serializer):
    organization = serializers.JSONField()
    email = serializers.EmailField()
    status = serializers.CharField()
    expires_at = serializers.DateTimeField()
    requires_password = serializers.BooleanField()


class UserAccountSetupCompleteResponseSerializer(serializers.Serializer):
    message = serializers.CharField()
    invitation_id = serializers.IntegerField()
    organization_id = serializers.IntegerField()
    user_id = serializers.IntegerField()
    created_user = serializers.BooleanField()


class UserBulkResultItemSerializer(serializers.Serializer):
    user_id = serializers.IntegerField()
    status = serializers.ChoiceField(choices=("success", "failed"))
    code = serializers.CharField()
    message = serializers.CharField()
    details = serializers.JSONField(required=False)


class UserBulkResponseSerializer(serializers.Serializer):
    requested_count = serializers.IntegerField()
    succeeded_count = serializers.IntegerField()
    failed_count = serializers.IntegerField()
    partial_success = serializers.BooleanField()
    results = UserBulkResultItemSerializer(many=True)


USER_FILTER_PARAMETERS = [
    OpenApiParameter("search", str, description="Search name, email, or matric/staff ID."),
    OpenApiParameter("unit_id", int, description="Filter by assigned unit."),
    OpenApiParameter("audience_id", int, description="Filter by active audience membership or pending invitation audience."),
    OpenApiParameter("status", str, enum=["active", "inactive"]),
    OpenApiParameter(
        "role", str,
        enum=["user", "super_admin", "unit_admin", "audience_admin", "read_only_admin"],
    ),
    OpenApiParameter(
        "access_status",
        str,
        description="Filter by the user's login/access lifecycle state.",
        enum=[
            "no_email", "pending_invitation", "pending_setup", "active",
            "invitation_expired", "invitation_revoked", "disabled",
        ],
    ),
]

USER_ID_PARAMETER = OpenApiParameter(
    "id",
    int,
    location=OpenApiParameter.PATH,
    description="Tenant user ID (`Users.user_id`).",
)


list_users_docs = extend_schema(
    tags=[USER_TAG],
    summary="List tenant users",
    description=(
        "Returns tenant- and role-scoped users with pagination, search, filters, and ordering. "
        "Unit Admin and Audience Admin visibility is restricted to assigned scopes."
    ),
    parameters=USER_FILTER_PARAMETERS + [
        OpenApiParameter("page", int),
        OpenApiParameter("page_size", int),
        OpenApiParameter(
            "ordering", str,
            enum=["full_name", "-full_name", "email", "-email", "date_added",
                  "-date_added", "last_login", "-last_login"],
        ),
    ],
    responses={200: PaginatedUserListResponseSerializer, 403: OpenApiResponse(description="Access denied")},
)


overview_users_docs = extend_schema(
    tags=[USER_TAG],
    summary="Get Users overview",
    description=(
        "Returns total users, access-ready active users, pending-access users, "
        "directory-only users without email, and subscription plan usage within "
        "the caller's scope. Legacy weekly-registration and unit-distribution "
        "fields remain available for compatibility."
    ),
    parameters=USER_FILTER_PARAMETERS[1:],
    responses={200: UserOverviewResponseSerializer, 403: OpenApiResponse(description="Access denied")},
)


bulk_send_user_invitations_docs = extend_schema(
    tags=[USER_TAG],
    summary="Send invitations to selected users",
    request=TenantUserBulkSelectionSerializer,
    responses={200: UserBulkResponseSerializer},
)


bulk_resend_user_invitations_docs = extend_schema(
    tags=[USER_TAG],
    summary="Resend invitations to selected users",
    request=TenantUserBulkSelectionSerializer,
    responses={200: UserBulkResponseSerializer},
)


bulk_deactivate_users_docs = extend_schema(
    tags=[USER_TAG],
    summary="Deactivate selected users",
    description=(
        "Returns per-user outcomes. Self-deactivation is blocked. Administrator "
        "selections require explicit confirmation and orphaned scopes must be "
        "reassigned individually before bulk deactivation."
    ),
    request=TenantUserBulkDeactivateSerializer,
    responses={200: UserBulkResponseSerializer},
)


bulk_assign_audience_users_docs = extend_schema(
    tags=[USER_TAG],
    summary="Assign selected users to an audience",
    request=TenantUserBulkAssignAudienceSerializer,
    responses={200: UserBulkResponseSerializer},
)


bulk_export_users_docs = extend_schema(
    tags=[USER_TAG],
    summary="Export selected users as CSV",
    request=TenantUserBulkSelectionSerializer,
    responses={(200, "text/csv"): OpenApiResponse(description="Selected users CSV export")},
)


retrieve_user_docs = extend_schema(
    tags=[USER_TAG],
    summary="Retrieve tenant user",
    description=(
        "Returns the full tenant profile, last successful login, audiences, "
        "attendance summary, the five most recent user audit activities, and "
        "available actions."
    ),
    parameters=[USER_ID_PARAMETER],
    responses={
        200: TenantUserDetailSerializer,
        403: OpenApiResponse(description="User is outside the caller's scope"),
        404: OpenApiResponse(description="User not found"),
    },
)


create_user_docs = extend_schema(
    tags=[USER_TAG],
    summary="Create tenant user",
    description="Creates one tenant user after enforcing plan, identity, unit, audience, role, and scope rules.",
    request=TenantUserWriteSerializer,
    responses={
        201: TenantUserDetailSerializer,
        400: OpenApiResponse(description="Validation or duplicate identity error"),
        403: OpenApiResponse(description="Access denied"),
    },
)


update_user_docs = extend_schema(
    tags=[USER_TAG],
    summary="Update tenant user",
    description=(
        "Updates tenant-facing identity, audiences, role, or status. "
        "Use the transfer action when changing units and the deactivate action when reassignment is required."
    ),
    parameters=[USER_ID_PARAMETER],
    request=TenantUserUpdateSerializer,
    responses={
        200: TenantUserDetailSerializer,
        400: OpenApiResponse(description="Validation, duplicate, or reassignment error"),
        403: OpenApiResponse(description="Access denied"),
        404: OpenApiResponse(description="User not found"),
    },
)


preview_user_import_docs = extend_schema(
    tags=[USER_TAG],
    summary="Preview tenant user CSV import",
    description=(
        "Validates a UTF-8 CSV without creating users. Required columns are Name, "
        "Matric/Staff ID, and Unit. The maximum is 5 MB and 5,000 rows."
    ),
    request=TenantUserImportPreviewSerializer,
    responses={
        200: UserImportPreviewResponseSerializer,
        400: OpenApiResponse(description="Invalid file structure or row validation"),
        403: OpenApiResponse(description="Access denied"),
    },
)


confirm_user_import_docs = extend_schema(
    tags=[USER_TAG],
    summary="Confirm tenant user CSV import",
    description="Creates valid preview rows only, skips flagged or newly duplicated rows, and is idempotent.",
    request=TenantUserImportConfirmSerializer,
    responses={
        200: UserImportConfirmResponseSerializer,
        400: OpenApiResponse(description="Import batch is invalid or expired"),
        403: OpenApiResponse(description="Access denied"),
    },
)


transfer_user_docs = extend_schema(
    tags=[USER_TAG],
    summary="Transfer tenant user",
    description="Moves a non-admin user to another unit, preserves history, and deactivates old audience memberships.",
    parameters=[USER_ID_PARAMETER],
    request=TenantUserTransferSerializer,
    responses={
        200: UserTransferResponseSerializer,
        400: OpenApiResponse(description="Invalid target or administrator must be reassigned first"),
        403: OpenApiResponse(description="Access denied"),
        404: OpenApiResponse(description="User not found"),
    },
)


activate_user_docs = extend_schema(
    tags=[USER_TAG],
    summary="Activate tenant user",
    parameters=[USER_ID_PARAMETER],
    request=TenantUserStatusSerializer,
    responses={
        200: UserStatusResponseSerializer,
        403: OpenApiResponse(description="Access denied"),
        404: OpenApiResponse(description="User not found"),
    },
)


deactivate_user_docs = extend_schema(
    tags=[USER_TAG],
    summary="Deactivate tenant user",
    description=(
        "Suspends tenant access without deleting history. Returns HTTP 409 with administrator scopes "
        "and eligible replacements if deactivation would orphan governance."
    ),
    parameters=[USER_ID_PARAMETER],
    request=TenantUserStatusSerializer,
    responses={
        200: UserStatusResponseSerializer,
        409: UserReassignmentBlockedResponseSerializer,
        400: OpenApiResponse(description="Invalid replacement"),
        403: OpenApiResponse(description="Access denied"),
        404: OpenApiResponse(description="User not found"),
    },
)


list_user_audit_logs_docs = extend_schema(
    tags=[USER_TAG],
    summary="List tenant user audit logs",
    parameters=[
        USER_ID_PARAMETER,
        OpenApiParameter("page", int),
        OpenApiParameter("page_size", int),
    ],
    responses={
        200: PaginatedUserAuditResponseSerializer,
        403: OpenApiResponse(description="Access denied"),
        404: OpenApiResponse(description="User not found"),
    },
)


duplicate_check_user_docs = extend_schema(
    tags=[USER_TAG],
    summary="Check tenant user identity availability",
    parameters=[
        OpenApiParameter("email", str),
        OpenApiParameter("matric_or_staff_id", str),
        OpenApiParameter("exclude_user_id", int, description="Exclude this user during edit validation."),
    ],
    responses={200: DuplicateCheckResponseSerializer, 403: OpenApiResponse(description="Access denied")},
)


invitation_status_user_docs = extend_schema(
    tags=[USER_TAG],
    summary="Get user invitation status",
    parameters=[USER_ID_PARAMETER],
    responses={
        200: UserAccessStatusResponseSerializer,
        403: OpenApiResponse(description="Access denied"),
        404: OpenApiResponse(description="User not found"),
    },
)


send_user_invitation_docs = extend_schema(
    tags=[USER_TAG],
    summary="Send user account invitation",
    description="Creates a single-use 72-hour setup invitation and queues a branded email after commit.",
    parameters=[USER_ID_PARAMETER],
    request=None,
    responses={
        201: UserAccessStatusResponseSerializer,
        400: OpenApiResponse(description="Email missing or access already active"),
        403: OpenApiResponse(description="Access denied"),
    },
)


resend_user_invitation_docs = extend_schema(
    tags=[USER_TAG],
    summary="Resend user account invitation",
    description="Revokes pending setup links, creates a new token, and queues a replacement email.",
    parameters=[USER_ID_PARAMETER],
    request=None,
    responses={
        200: UserAccessStatusResponseSerializer,
        400: OpenApiResponse(description="Email missing or access already active"),
        403: OpenApiResponse(description="Access denied"),
    },
)


revoke_user_invitation_docs = extend_schema(
    tags=[USER_TAG],
    summary="Revoke user account invitation",
    parameters=[USER_ID_PARAMETER],
    request=None,
    responses={
        200: UserAccessStatusResponseSerializer,
        400: OpenApiResponse(description="No pending invitation"),
        403: OpenApiResponse(description="Access denied"),
    },
)


inspect_user_account_setup_docs = extend_schema(
    tags=[USER_TAG],
    summary="Inspect account setup invitation",
    auth=[],
    responses={
        200: UserAccountSetupInspectResponseSerializer,
        404: OpenApiResponse(description="Invitation not found"),
    },
)


complete_user_account_setup_docs = extend_schema(
    tags=[USER_TAG],
    summary="Complete account setup invitation",
    description=(
        "New SynkUp accounts must choose a password. Existing SynkUp accounts accept access "
        "without changing their current password."
    ),
    auth=[],
    request=UserAccountSetupSerializer,
    responses={
        200: UserAccountSetupCompleteResponseSerializer,
        400: OpenApiResponse(description="Invalid, expired, revoked, or already-used invitation"),
        404: OpenApiResponse(description="Invitation not found"),
    },
)
