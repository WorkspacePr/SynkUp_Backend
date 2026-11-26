"""Tenant Settings API documentation for drf-spectacular."""
from drf_spectacular.utils import OpenApiExample, OpenApiResponse, extend_schema
from rest_framework import serializers
from api.settings_serializers import AccountProfileUpdateSerializer


SETTINGS_TAG = "Tenant - Settings"


class OrganizationSettingsSerializer(serializers.Serializer):
    organization_id = serializers.IntegerField()
    name = serializers.CharField()
    primary_admin_email = serializers.EmailField(allow_null=True)
    subdomain = serializers.CharField()
    status = serializers.CharField()


class CurrentSettingsUserSerializer(serializers.Serializer):
    user_id = serializers.IntegerField()
    email = serializers.EmailField()
    first_name = serializers.CharField(allow_null=True)
    last_name = serializers.CharField(allow_null=True)
    full_name = serializers.CharField()


class SettingsAccessSerializer(serializers.Serializer):
    effective_role = serializers.CharField(allow_null=True)
    roles = serializers.ListField(child=serializers.CharField())
    permissions = serializers.ListField(child=serializers.CharField())
    has_org_wide_role = serializers.BooleanField()
    unit_scope = serializers.ListField(child=serializers.IntegerField())
    audience_scope = serializers.ListField(child=serializers.IntegerField())


class AttendancePolicySerializer(serializers.Serializer):
    dynamic_qr_only = serializers.BooleanField()
    members_only_check_in = serializers.BooleanField()
    online_validation_only = serializers.BooleanField()
    configurable = serializers.BooleanField()


class SettingsBootstrapSerializer(serializers.Serializer):
    organization = OrganizationSettingsSerializer()
    current_user = CurrentSettingsUserSerializer()
    access = SettingsAccessSerializer()
    attendance_policy = AttendancePolicySerializer()


class OrganizationSettingsUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(required=False, max_length=255)
    primary_admin_email = serializers.EmailField(required=False)


class EmailChangeRequestSerializer(serializers.Serializer):
    new_email = serializers.EmailField()
    current_password = serializers.CharField(write_only=True)


class EmailChangeRequestResponseSerializer(serializers.Serializer):
    message = serializers.CharField()
    pending_email = serializers.CharField()
    expires_at = serializers.DateTimeField()


class EmailChangeConfirmSerializer(serializers.Serializer):
    token = serializers.CharField(write_only=True)


class PasswordChangeSerializer(serializers.Serializer):
    current_password = serializers.CharField(write_only=True)
    new_password = serializers.CharField(write_only=True)
    new_password_confirm = serializers.CharField(write_only=True)


class SettingsMessageSerializer(serializers.Serializer):
    message = serializers.CharField()


settings_bootstrap_docs = extend_schema(
    tags=[SETTINGS_TAG], summary="Get tenant Settings workspace data",
    description=("Returns safe Settings data for the authenticated tenant member. Organization, user, roles, "
                 "permissions, and scopes are resolved from the current tenant session and cannot be supplied by the client. "
                 "Attendance policy is fixed for MVP and read-only."),
    responses={200: SettingsBootstrapSerializer, 401: OpenApiResponse(description="Authentication required")},
    examples=[OpenApiExample("Settings response", response_only=True, value={
        "organization": {"organization_id": 12, "name": "SynkUp University", "primary_admin_email": "admin@synkup.edu", "subdomain": "synkup", "status": "active"},
        "current_user": {"user_id": 44, "email": "admin@synkup.edu", "first_name": "Jane", "last_name": "Doe", "full_name": "Jane Doe"},
        "access": {"effective_role": "Super Admin", "roles": ["Super Admin"], "permissions": [], "has_org_wide_role": True, "unit_scope": [], "audience_scope": []},
        "attendance_policy": {"dynamic_qr_only": True, "members_only_check_in": True, "online_validation_only": True, "configurable": False},
    })],
)

organization_settings_patch_docs = extend_schema(
    tags=[SETTINGS_TAG], summary="Update organization Settings profile",
    description=("Updates only the organization name and primary administrator contact. Requires the existing primary-admin "
                 "or organization-wide Super Admin permission. The primary admin must be an active administrator in the current tenant."),
    request=OrganizationSettingsUpdateSerializer,
    responses={200: OrganizationSettingsSerializer, 400: OpenApiResponse(description="Validation error"), 403: OpenApiResponse(description="Organization-wide admin required")},
)

email_change_request_docs = extend_schema(
    tags=[SETTINGS_TAG], summary="Request an account email change",
    description=("Requests an email change for the authenticated account only. The new address is not applied until its opaque, "
                 "single-use, time-limited verification token is confirmed. The response is intentionally generic."),
    request=EmailChangeRequestSerializer,
    responses={200: EmailChangeRequestResponseSerializer, 400: OpenApiResponse(description="Invalid request"), 429: OpenApiResponse(description="Too many requests")},
)

email_change_confirm_docs = extend_schema(
    tags=[SETTINGS_TAG], summary="Confirm an account email change",
    description="Confirms the email change token for the authenticated account and current tenant. Used, cancelled, expired, and invalid tokens are rejected.",
    request=EmailChangeConfirmSerializer, responses={200: SettingsMessageSerializer, 400: OpenApiResponse(description="Invalid or expired verification token")},
)

password_change_docs = extend_schema(
    tags=[SETTINGS_TAG], summary="Change the signed-in account password",
    description="Requires the current password and a matching policy-compliant new password. Existing recorded login sessions are revoked after success.",
    request=PasswordChangeSerializer, responses={200: SettingsMessageSerializer, 400: OpenApiResponse(description="Invalid password change request")},
)

password_reset_docs = extend_schema(
    tags=[SETTINGS_TAG], summary="Send a password reset link to the signed-in account",
    description="Uses the existing tenant password-reset workflow and derives the recipient and tenant entirely from the authenticated session.",
    request=None, responses={200: SettingsMessageSerializer},
)


account_profile_patch_docs = extend_schema(
    tags=[SETTINGS_TAG], summary="Update the signed-in account profile",
    description=("Requires authentication and active organization membership. Super Admin, Unit Admin and Audience Admin "
                 "can update their own names without organization-wide permissions. Only first_name and last_name are accepted; "
                 "at least one is required. Values must be strings, trimmed, non-blank, non-null, and at most 150 characters "
                 "(or the model limit if lower). Unknown fields, including user IDs and privilege fields, are rejected. "
                 "Returns fresh profile details directly, using the same identity as Settings current_user."),
    request=AccountProfileUpdateSerializer,
    responses={200: CurrentSettingsUserSerializer, 400: OpenApiResponse(description="Field-specific validation errors"),
               401: OpenApiResponse(description="Authentication required"),
               403: OpenApiResponse(description="Active organization membership required")},
    examples=[OpenApiExample("Update names", request_only=True, value={'first_name': 'Jane', 'last_name': 'Doe'}),
              OpenApiExample("Updated profile", response_only=True, value={
                  'user_id': 123, 'email': 'jane@example.com', 'first_name': 'Jane', 'last_name': 'Doe', 'full_name': 'Jane Doe'})],
)
