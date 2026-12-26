from rest_framework import serializers
from drf_spectacular.utils import extend_schema_field
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError

from api.models import AudienceMember, OrganizationUserIdentifier, OrganizationUserRole, OrganizationUsers
from api.services.user_management_service import (
    admin_assignments,
    get_actor_scope,
    orphaned_admin_scopes,
    primary_role,
    role_api_value,
)
from api.services.tenant_scope_service import audience_is_in_scope, resolve_tenant_scope, scope_queryset
from api.services.user_access_service import access_invitation_payload


USER_DETAIL_RECENT_ACTIVITY_LIMIT = 5


class TenantUserUnitSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()


class TenantUserAudienceSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()


class TenantUserAttendanceSummarySerializer(serializers.Serializer):
    sessions_attended = serializers.IntegerField()
    late_count = serializers.IntegerField()
    absences = serializers.IntegerField()
    last_attendance = serializers.DateField(allow_null=True)


class TenantUserRecentActivitySerializer(serializers.Serializer):
    id = serializers.IntegerField()
    title = serializers.CharField()
    timestamp = serializers.DateTimeField()


class TenantUserAvailableActionsSerializer(serializers.Serializer):
    can_edit = serializers.BooleanField()
    can_transfer = serializers.BooleanField()
    can_deactivate = serializers.BooleanField()
    requires_reassignment_before_deactivation = serializers.BooleanField()


class TenantUserListSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(source="user_id")
    full_name = serializers.CharField(source="display_name", allow_null=True)
    email = serializers.EmailField(source="contact_email", allow_null=True)
    matric_or_staff_id = serializers.SerializerMethodField()
    unit = serializers.SerializerMethodField()
    audiences = serializers.SerializerMethodField()
    role = serializers.SerializerMethodField()
    status = serializers.SerializerMethodField()
    date_added = serializers.SerializerMethodField()
    last_login = serializers.DateTimeField(source="user.last_login", allow_null=True)
    created_at = serializers.DateTimeField(source="user.created_at")
    updated_at = serializers.DateTimeField(source="user.updated_at")
    access_status = serializers.CharField(read_only=True)
    login_enabled = serializers.SerializerMethodField()
    invitation = serializers.SerializerMethodField()

    class Meta:
        model = OrganizationUsers
        fields = (
            "id", "full_name", "email", "matric_or_staff_id", "unit",
            "audiences", "role", "status",
            "date_added", "last_login", "created_at", "updated_at",
            "access_status", "login_enabled", "invitation",
        )

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_matric_or_staff_id(self, obj):
        identifier = next(
            (item for item in obj.user.organization_identifiers.all() if item.is_active),
            None,
        )
        return identifier.identifier_value if identifier else None

    def _audiences(self, obj):
        request = self.context.get("request")
        scope = resolve_tenant_scope(request) if request else None
        if obj.membership_status == "pending":
            invitation = obj.access_invitations.select_related("invited_audience").order_by("-created_at", "-pk").first()
            if invitation and invitation.invited_audience and (scope is None or audience_is_in_scope(scope, invitation.invited_audience)):
                return [invitation.invited_audience]
        return [
            item.audience for item in obj.user.audiencemember_set.all()
            if item.is_active and item.audience.organization_id == obj.organization_id
            and (scope is None or audience_is_in_scope(scope, item.audience))
        ]

    @extend_schema_field(TenantUserUnitSerializer(allow_null=True))
    def get_unit(self, obj):
        if not obj.unit:
            return None
        return {"id": obj.unit_id, "name": obj.unit.name}

    @extend_schema_field(serializers.DateField(allow_null=True))
    def get_date_added(self, obj):
        return (obj.joined_at or obj.invited_at).date() if (obj.joined_at or obj.invited_at) else None

    @extend_schema_field(TenantUserAudienceSerializer(many=True))
    def get_audiences(self, obj):
        return [
            {"id": audience.audience_id, "name": audience.name}
            for audience in self._audiences(obj)
        ]

    @extend_schema_field(serializers.CharField())
    def get_role(self, obj):
        return role_api_value(primary_role(obj))

    @extend_schema_field(serializers.CharField())
    def get_status(self, obj):
        return "active" if obj.is_active and obj.membership_status == "active" else "inactive"

    @extend_schema_field(serializers.BooleanField())
    def get_login_enabled(self, obj):
        return obj.access_status == "active" and obj.is_active and obj.membership_status == "active"

    @extend_schema_field(serializers.JSONField(allow_null=True))
    def get_invitation(self, obj):
        return access_invitation_payload(obj)["invitation"]


class TenantUserDetailSerializer(TenantUserListSerializer):
    attendance_summary = serializers.SerializerMethodField()
    recent_activity = serializers.SerializerMethodField()
    available_actions = serializers.SerializerMethodField()

    class Meta(TenantUserListSerializer.Meta):
        fields = TenantUserListSerializer.Meta.fields + (
            "attendance_summary", "recent_activity", "available_actions",
        )

    @extend_schema_field(TenantUserAttendanceSummarySerializer())
    def get_attendance_summary(self, obj):
        records = obj.user.attendance_records.filter(
            session__organization=obj.organization,
        )
        if request := self.context.get("request"):
            records = scope_queryset(records, resolve_tenant_scope(request))
        counts = {status: records.filter(status=status).count() for status in ("PRESENT", "LATE", "ABSENT")}
        last_record = records.order_by("-recorded_at_server", "-created_at").first()
        return {
            "sessions_attended": counts["PRESENT"] + counts["LATE"],
            "late_count": counts["LATE"],
            "absences": counts["ABSENT"],
            "last_attendance": (last_record.recorded_at_server or last_record.created_at).date() if last_record else None,
        }

    @extend_schema_field(TenantUserRecentActivitySerializer(many=True))
    def get_recent_activity(self, obj):
        logs = obj.organization.tenant_audit_logs.filter(
            target_entity_type="user",
            target_entity_id=str(obj.user_id),
        )
        if request := self.context.get("request"):
            logs = scope_queryset(logs, resolve_tenant_scope(request))
        logs = logs.select_related("actor_user").order_by(
            "-created_at", "-id",
        )[:USER_DETAIL_RECENT_ACTIVITY_LIMIT]
        return [
            {
                "id": log.id,
                "title": log.action,
                "timestamp": log.created_at,
            }
            for log in logs
        ]

    @extend_schema_field(TenantUserAvailableActionsSerializer())
    def get_available_actions(self, obj):
        request = self.context.get("request")
        if not request:
            return {
                "can_edit": False,
                "can_transfer": False,
                "can_deactivate": False,
                "requires_reassignment_before_deactivation": bool(orphaned_admin_scopes(obj)),
            }
        scope = get_actor_scope(request.user, obj.organization)
        is_scoped = scope["is_super_admin"] or obj.unit_id in scope["unit_ids"]
        is_admin = admin_assignments(obj).exists()
        return {
            "can_edit": is_scoped,
            "can_transfer": is_scoped and (scope["is_super_admin"] or not is_admin),
            "can_deactivate": is_scoped and (scope["is_super_admin"] or not is_admin),
            "requires_reassignment_before_deactivation": bool(orphaned_admin_scopes(obj)),
        }


class TenantUserWriteSerializer(serializers.Serializer):
    full_name = serializers.CharField(max_length=255)
    email = serializers.EmailField(required=False, allow_blank=True, allow_null=True)
    matric_or_staff_id = serializers.CharField(max_length=255)
    unit_id = serializers.IntegerField()
    initial_audience_ids = serializers.ListField(
        child=serializers.IntegerField(), required=False, default=list,
    )
    role = serializers.CharField(max_length=100, required=False, default="user")
    status = serializers.ChoiceField(
        choices=("Active", "Inactive", "active", "inactive"),
        required=False,
        default="Active",
    )
    send_invitation = serializers.BooleanField(required=False, default=True, write_only=True)

    def validate_full_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Full name is required.")
        return value

    def validate_email(self, value):
        return (value or "").strip().lower() or None

    def validate_matric_or_staff_id(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Matric/Staff ID is required.")
        return value


class TenantUserUpdateSerializer(serializers.Serializer):
    full_name = serializers.CharField(max_length=255, required=False)
    email = serializers.EmailField(required=False, allow_blank=True, allow_null=True)
    matric_or_staff_id = serializers.CharField(max_length=255, required=False)
    unit_id = serializers.IntegerField(required=False)
    audience_ids = serializers.ListField(child=serializers.IntegerField(), required=False)
    role = serializers.CharField(max_length=100, required=False)
    status = serializers.ChoiceField(choices=("Active", "Inactive", "active", "inactive"), required=False)
    reason = serializers.CharField(required=False, allow_blank=True)

    def validate_full_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Full name cannot be blank.")
        return value

    def validate_email(self, value):
        return (value or "").strip().lower() or None

    def validate_matric_or_staff_id(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Matric/Staff ID cannot be blank.")
        return value


class TenantUserTransferSerializer(serializers.Serializer):
    target_unit_id = serializers.IntegerField()
    audience_ids = serializers.ListField(child=serializers.IntegerField(), required=False, default=list)
    reason = serializers.CharField(required=False, allow_blank=True)


class TenantUserStatusSerializer(serializers.Serializer):
    reason = serializers.CharField(required=False, allow_blank=True)
    replacement_admin_id = serializers.IntegerField(required=False)


class TenantUserBulkSelectionSerializer(serializers.Serializer):
    user_ids = serializers.ListField(
        child=serializers.IntegerField(),
        allow_empty=False,
        max_length=5000,
    )

    def validate_user_ids(self, value):
        return list(dict.fromkeys(value))


class TenantUserBulkDeactivateSerializer(TenantUserBulkSelectionSerializer):
    reason = serializers.CharField(required=False, allow_blank=True)
    confirm_admins = serializers.BooleanField(required=False, default=False)


class TenantUserBulkAssignAudienceSerializer(TenantUserBulkSelectionSerializer):
    audience_id = serializers.IntegerField()


class TenantUserImportPreviewSerializer(serializers.Serializer):
    file = serializers.FileField()


class TenantUserImportConfirmSerializer(serializers.Serializer):
    import_id = serializers.CharField()
    send_invitations = serializers.BooleanField(required=False, default=False)


class UserAccountSetupSerializer(serializers.Serializer):
    password = serializers.CharField(write_only=True, min_length=8, required=False)
    password_confirm = serializers.CharField(write_only=True, required=False)

    def validate(self, attrs):
        password = attrs.get("password")
        password_confirm = attrs.get("password_confirm")
        if password or password_confirm:
            if password != password_confirm:
                raise serializers.ValidationError({
                    "password_confirm": "Passwords do not match."
                })
            try:
                validate_password(password)
            except DjangoValidationError as exc:
                raise serializers.ValidationError({"password": list(exc.messages)})
        return attrs
