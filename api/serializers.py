import os
from urllib.parse import urljoin

from rest_framework import serializers
from drf_spectacular.utils import extend_schema_field

from .models import (AttendanceSession, UserProfile, Users, Organizations,
                     Unit, OrganizationAudience, Modules, OrganizationModules,
                     Roles, Permissions, Plan, RolePermissions, Billing,
                     Notifications, ActivityLogs, Invitations, Reports,
                     LoginSessions, SupportTickets, TwoFactorAuth, PasswordResetRequests,
                     SystemHealth, SystemConfigurations, Settings, OrganizationConfigurations,
                     OrganizationUsers, OrganizationUserIdentifier, OrganizationSubscription, AudienceMember,
                     OrganizationRole, OrganizationOnboarding, OrganizationUserRole,
                     OrganizationOnboardingStep, TenantAuditLog, PlatformAuditLog,
                     ReferenceCategory, ReferenceItem)
from django.contrib.auth import authenticate
from django.contrib.auth.hashers import check_password
from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.contrib.auth.password_validation import validate_password
from django.utils import timezone
from django.utils.text import slugify
from datetime import datetime
from dateutil.relativedelta import relativedelta

from .services.registration_verification_service import (
    is_reserved_subdomain,
    normalize_subdomain,
    validate_subdomain_format,
)
from .services.reference_data_service import validate_reference_code


ORGANIZATION_LOGO_ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png"}
ORGANIZATION_LOGO_ALLOWED_SIGNATURES = {
    b"\x89PNG\r\n\x1a\n": "png",
    b"\xff\xd8\xff": "jpeg",
}
ORGANIZATION_LOGO_MAX_BYTES = 2 * 1024 * 1024


def _validate_reference_serializer_value(
    category_code,
    value,
    field_label,
    *,
    allow_blank=False,
    store_as="code",
    require_category=False,
):
    normalized = (value or "").strip()
    if not normalized:
        if allow_blank:
            return normalized
        raise serializers.ValidationError(f"{field_label} is required.")

    resolved = validate_reference_code(
        category_code,
        normalized,
        allow_blank=allow_blank,
        return_normalized=True,
        return_field=store_as,
        require_category=require_category,
    )
    if resolved is None:
        raise serializers.ValidationError(
            f"Select a valid {field_label.lower()}."
        )
    return resolved


class UserProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = UserProfile
        fields = '__all__'


class UserSerializer(serializers.ModelSerializer):
    profile = UserProfileSerializer(source='userprofile', read_only=True)

    class Meta:
        model = Users
        fields = ['user_id', 'username', 'email', 'first_name', 'last_name',
                  'is_active', 'is_verified', 'created_at', 'updated_at', 'profile']
        read_only_fields = ['user_id', 'created_at']

    def get_organization_roles(self, obj):
        from api.models import OrganizationUserRole
        roles = OrganizationUserRole.objects.filter(user=obj)

        return [
            {
                "organization_id": r.organization.organization_id,
                "organization_name": r.organization.name,
                "role": r.role.name
            }
            for r in roles
        ]


class UserRegistrationSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, min_length=8)
    password_confirm = serializers.CharField(write_only=True)

    class Meta:
        model = Users
        fields = ['username', 'email', 'password', 'password_confirm']

    def validate(self, data):
        if data['password'] != data['password_confirm']:
            raise serializers.ValidationError("Passwords don't match")
        return data

    def create(self, validated_data):
        validated_data.pop('password_confirm')
        password = validated_data.pop('password')

        user = Users.objects.create(
            **validated_data,
            created_at=timezone.now().isoformat()
        )

        user.set_password(password)
        user.save()

        UserProfile.objects.create(user=user)
        return user


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True)

    def validate(self, data):
        email = data.get('email')
        password = data.get('password')

        if email and password:
            user = authenticate(email=email, password=password)
            if not user:
                raise serializers.ValidationError('Invalid credentials')
            if not user.is_active:
                raise serializers.ValidationError('User account is disabled')
            data['user'] = user
        else:
            raise serializers.ValidationError(
                'Must include email and password')

        return data


class TenantOrganizationHintSerializer(serializers.Serializer):
    subdomain = serializers.CharField(required=False, allow_blank=False)

    def validate_subdomain(self, value):
        return normalize_subdomain(value)


class TenantLoginSerializer(serializers.Serializer):
    organization_hint = TenantOrganizationHintSerializer(required=False, allow_null=True)
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True)
    remember = serializers.BooleanField(required=False, default=False)


class MemberMobileLoginSerializer(serializers.Serializer):
    organization_identifier = serializers.CharField()
    login_identifier = serializers.CharField()
    password = serializers.CharField(write_only=True)
    remember = serializers.BooleanField(required=False, default=False)

    def validate_organization_identifier(self, value):
        return normalize_subdomain(value)

    def validate_login_identifier(self, value):
        normalized = (value or "").strip()
        if not normalized:
            raise serializers.ValidationError("Email or staff/matric number is required.")
        return normalized

    def validate_email(self, value):
        return (value or "").strip().lower()


class TenantLoginVerifySerializer(serializers.Serializer):
    challenge_id = serializers.CharField()
    code = serializers.CharField(min_length=6, max_length=6)

    def validate_code(self, value):
        normalized = (value or "").strip()
        if not normalized.isdigit() or len(normalized) != 6:
            raise serializers.ValidationError("Code must be a 6-digit string.")
        return normalized


class TenantLoginResendSerializer(serializers.Serializer):
    challenge_id = serializers.CharField()


class TenantPasswordResetRequestSerializer(serializers.Serializer):
    organization_hint = TenantOrganizationHintSerializer()
    email = serializers.EmailField()

    def validate_email(self, value):
        return (value or "").strip().lower()


class TenantPasswordResetConfirmSerializer(serializers.Serializer):
    organization_hint = TenantOrganizationHintSerializer()
    uid = serializers.CharField()
    token = serializers.CharField()
    new_password = serializers.CharField(write_only=True, min_length=8)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        try:
            validate_password(attrs["new_password"])
        except DjangoValidationError as exc:
            raise serializers.ValidationError({
                "new_password": list(exc.messages)
            })
        return attrs


class MemberChangePasswordSerializer(serializers.Serializer):
    current_password = serializers.CharField(write_only=True)
    new_password = serializers.CharField(write_only=True, min_length=8)
    new_password_confirm = serializers.CharField(write_only=True)

    def validate(self, attrs):
        user = self.context["request"].user
        if not check_password(attrs["current_password"], user.password):
            raise serializers.ValidationError({
                "current_password": ["Current password is incorrect."]
            })
        if attrs["new_password"] != attrs["new_password_confirm"]:
            raise serializers.ValidationError({
                "new_password_confirm": ["Passwords do not match."]
            })
        password = attrs["new_password"]
        if not any(char.isupper() for char in password) or not any(
            char.islower() for char in password
        ) or not any(char.isdigit() for char in password):
            raise serializers.ValidationError({
                "new_password": ["Password must include uppercase, lowercase, and number characters."]
            })
        try:
            validate_password(password, user=user)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"new_password": list(exc.messages)})
        return attrs


class TenantDiscoverySerializer(serializers.Serializer):
    subdomain = serializers.CharField()

    def validate_subdomain(self, value):
        return (value or "").strip().lower()


class TenantDiscoveryOrganizationResponseSerializer(serializers.Serializer):
    organization_id = serializers.IntegerField()
    name = serializers.CharField()
    subdomain = serializers.CharField()
    domain = serializers.CharField()
    logo = serializers.CharField(allow_null=True)
    status = serializers.CharField()


class TenantDiscoveryAuthenticationResponseSerializer(serializers.Serializer):
    email_password = serializers.BooleanField()
    google_sso = serializers.BooleanField()
    microsoft_sso = serializers.BooleanField()


class TenantDiscoveryResponseSerializer(serializers.Serializer):
    success = serializers.BooleanField()
    organization = TenantDiscoveryOrganizationResponseSerializer()
    authentication = TenantDiscoveryAuthenticationResponseSerializer()
    next_step = serializers.CharField()


class OrganizationSerializer(serializers.ModelSerializer):
    plan = serializers.CharField(
        source="organizationsubscription.plan.plan",
        read_only=True
    )

    class Meta:
        model = Organizations
        fields = '__all__'
        read_only_fields = ['organization_id', 'created_at']

    def create(self, validated_data):
        validated_data['created_at'] = timezone.now().isoformat()
        return super().create(validated_data)


class ReferenceItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = ReferenceItem
        fields = [
            "code",
            "label",
            "description",
            "metadata",
            "sort_order",
        ]


class ReferenceCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = ReferenceCategory
        fields = [
            "code",
            "name",
        ]


def _generate_unique_organization_slug(name, subdomain, organization_id=None):
    base_slug = slugify(name or subdomain or "")
    if not base_slug:
        base_slug = slugify(subdomain or "organization")

    slug = base_slug
    counter = 2

    while Organizations.objects.exclude(
        organization_id=organization_id
    ).filter(slug=slug).exists():
        slug = f"{base_slug}-{counter}"
        counter += 1

    return slug


class SystemAdminOrganizationUpsertSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=255)
    official_email = serializers.EmailField()
    organization_type = serializers.CharField(max_length=50)
    industry_sector = serializers.CharField(max_length=100)
    country = serializers.CharField(
        max_length=100,
        required=False,
        default="Nigeria"
    )
    city = serializers.CharField(
        max_length=100,
        required=False,
        allow_blank=True,
        allow_null=True,
    )
    subdomain = serializers.CharField(max_length=255)
    plan = serializers.CharField(
        max_length=100,
        required=False,
        allow_blank=True
    )

    first_name = serializers.CharField(max_length=150, required=False)
    last_name = serializers.CharField(max_length=150, required=False)
    email = serializers.EmailField(required=False)
    password = serializers.CharField(
        write_only=True,
        min_length=8,
        required=False
    )
    password_confirm = serializers.CharField(
        write_only=True,
        required=False
    )
    verification_token = serializers.CharField(
        write_only=True,
        required=False,
        allow_blank=False
    )

    @staticmethod
    def _resolve_default_plan():
        """
        Resolve the default plan for organization creation/update when
        no plan is explicitly provided.
        Preference order:
        1. free trial naming variants
        2. free naming variants
        3. first active plan
        """
        preferred_names = [
            "free trial",
            "free_trial",
            "free-trial",
            "free",
        ]

        for candidate in preferred_names:
            plan = Plan.objects.filter(
                plan=candidate,
                is_active=True
            ).first()
            if plan:
                return plan

        return Plan.objects.filter(is_active=True).order_by("plan").first()

    def validate_plan(self, value):
        normalized = (value or "").strip().lower()
        if self.context.get("public_registration"):
            raise serializers.ValidationError(
                "Plan selection is not available during onboarding. Organizations start on Free Trial."
            )
        if not normalized:
            default_plan = self._resolve_default_plan()
            if not default_plan:
                raise serializers.ValidationError(
                    "No active plan is available. Please create and activate a plan first."
                )
            return default_plan.plan

        if not Plan.objects.filter(plan=normalized, is_active=True).exists():
            raise serializers.ValidationError(
                f"Plan '{normalized}' not found or inactive"
            )
        return normalized

    def validate_subdomain(self, value):
        normalized = normalize_subdomain(value)
        format_error = validate_subdomain_format(normalized)
        if format_error:
            raise serializers.ValidationError(format_error)
        if is_reserved_subdomain(normalized):
            raise serializers.ValidationError("This subdomain is reserved and cannot be used.")
        return normalized

    def validate_country(self, value):
        return _validate_reference_serializer_value(
            "country",
            value or "Nigeria",
            "Country",
            store_as="label",
        )

    def validate_organization_type(self, value):
        return _validate_reference_serializer_value(
            "organization_type",
            value,
            "Organization type",
            store_as="label",
        )

    def validate_industry_sector(self, value):
        return _validate_reference_serializer_value(
            "industry_sector",
            value,
            "Industry sector",
            store_as="label",
        )

    def validate(self, attrs):
        attrs = super().validate(attrs)

        instance = getattr(self, "instance", None)
        is_create = instance is None
        is_public_registration = bool(self.context.get("public_registration"))

        if is_create:
            required_personal_fields = [
                "first_name",
                "last_name",
                "email",
                "password",
                "password_confirm",
            ]

            missing_fields = []
            for field in required_personal_fields:
                value = attrs.get(field)
                if value in (None, ""):
                    missing_fields.append(field)

            if missing_fields:
                raise serializers.ValidationError({
                    field: "This field is required."
                    for field in missing_fields
                })

        password = attrs.get("password")
        password_confirm = attrs.get("password_confirm")

        if password or password_confirm:
            if not password:
                raise serializers.ValidationError({
                    "password": "Password is required when confirming a password."
                })
            if not password_confirm:
                raise serializers.ValidationError({
                    "password_confirm": "Please confirm the password."
                })
            if password != password_confirm:
                raise serializers.ValidationError({
                    "password_confirm": "Passwords don't match"
                })
            try:
                validate_password(password)
            except DjangoValidationError as exc:
                raise serializers.ValidationError({
                    "password": list(exc.messages)
                })

        current_org_id = instance.organization_id if instance else None
        current_admin_id = None

        if instance:
            current_admin = instance.memberships.select_related("user").filter(
                is_active=True
            ).first()
            current_admin_id = current_admin.user_id if current_admin else None

        subdomain = attrs.get("subdomain")
        if subdomain:
            subdomain_qs = Organizations.objects.exclude(
                organization_id=current_org_id
            ).filter(subdomain=subdomain)
            if subdomain_qs.exists():
                raise serializers.ValidationError({
                    "subdomain": "An organization with this subdomain already exists."
                })

        resolved_name = attrs.get("name") or getattr(instance, "name", None)
        resolved_subdomain = attrs.get("subdomain") or getattr(instance, "subdomain", None)

        slug = _generate_unique_organization_slug(
            resolved_name,
            resolved_subdomain,
            current_org_id
        )
        attrs["slug"] = slug

        email = attrs.get("email")
        if email:
            email_qs = Users.objects.exclude(user_id=current_admin_id).filter(email=email)
            if email_qs.exists():
                raise serializers.ValidationError({
                    "email": "A user with this email already exists."
                })

        attrs["country"] = self.validate_country(
            attrs.get("country", getattr(instance, "country", "Nigeria"))
        )

        plan_value = attrs.get("plan")
        if is_public_registration and plan_value not in (None, ""):
            raise serializers.ValidationError({
                "plan": [
                    "Plan selection is not available during onboarding. Organizations start on Free Trial."
                ]
            })

        if plan_value is None and instance is None and not is_public_registration:
            default_plan = self._resolve_default_plan()
            if not default_plan:
                raise serializers.ValidationError({
                    "plan": "No active plan is available. Please create and activate a plan first."
                })
            attrs["plan"] = default_plan.plan
            attrs["plan_obj"] = default_plan
        elif plan_value is not None and not is_public_registration:
            normalized_plan = self.validate_plan(plan_value)
            attrs["plan"] = normalized_plan
            attrs["plan_obj"] = Plan.objects.get(plan=normalized_plan)

        return attrs

class UnitSerializer(serializers.ModelSerializer):

    class Meta:
        model = Unit
        fields = '__all__'
        read_only_fields = ('organization',)


class UnitAdminSummarySerializer(serializers.Serializer):
    user_id = serializers.IntegerField()
    membership_id = serializers.IntegerField(allow_null=True)
    email = serializers.EmailField()
    username = serializers.CharField(allow_blank=True, allow_null=True)
    first_name = serializers.CharField(allow_blank=True, allow_null=True)
    last_name = serializers.CharField(allow_blank=True, allow_null=True)
    display_name = serializers.CharField()
    membership_status = serializers.CharField(allow_blank=True, allow_null=True)
    user_status = serializers.CharField()
    unit_id = serializers.IntegerField(allow_null=True)
    role_assignment_id = serializers.IntegerField()
    is_primary_contact = serializers.BooleanField(default=False)


class UnitAdminCandidateSerializer(serializers.Serializer):
    user_id = serializers.IntegerField()
    name = serializers.CharField()
    email = serializers.EmailField()
    role = serializers.CharField(allow_null=True)
    eligible_roles = serializers.ListField(child=serializers.CharField())
    status = serializers.CharField()
    assigned_unit_id = serializers.IntegerField(allow_null=True)
    current_scope = serializers.JSONField()
    is_primary_admin = serializers.BooleanField()


class UnitAudienceListItemSerializer(serializers.ModelSerializer):
    audience_type_label = serializers.CharField(source='get_audience_type_display', read_only=True)
    total_members = serializers.SerializerMethodField()
    assigned_admin_count = serializers.SerializerMethodField()
    status = serializers.SerializerMethodField()

    class Meta:
        model = OrganizationAudience
        fields = [
            'audience_id',
            'name',
            'audience_type',
            'audience_type_label',
            'description',
            'expected_member_count',
            'total_members',
            'assigned_admin_count',
            'status',
            'is_active',
            'is_archived',
            'created_at',
            'updated_at',
        ]

    def get_total_members(self, obj):
        return getattr(obj, 'total_members', None) or AudienceMember.objects.filter(
            audience=obj,
            is_active=True,
        ).count()

    def get_assigned_admin_count(self, obj):
        return OrganizationUserRole.objects.filter(
            organization=obj.organization,
            audience=obj,
            role__name='Audience Admin',
        ).count()

    def get_status(self, obj):
        if obj.is_archived:
            return 'archived'
        return 'active' if obj.is_active else 'inactive'


class UnitUserListItemSerializer(serializers.ModelSerializer):
    user_id = serializers.IntegerField(source='user.user_id', read_only=True)
    email = serializers.EmailField(source='user.email', read_only=True)
    username = serializers.CharField(source='user.username', read_only=True)
    first_name = serializers.CharField(source='user.first_name', read_only=True)
    last_name = serializers.CharField(source='user.last_name', read_only=True)
    display_name = serializers.SerializerMethodField()
    identifier_value = serializers.SerializerMethodField()
    roles = serializers.SerializerMethodField()
    unit_name = serializers.CharField(source='unit.name', read_only=True)

    class Meta:
        model = OrganizationUsers
        fields = [
            'user_id',
            'email',
            'username',
            'first_name',
            'last_name',
            'display_name',
            'membership_status',
            'membership_type',
            'is_active',
            'joined_at',
            'identifier_value',
            'roles',
            'unit_name',
        ]

    def get_display_name(self, obj):
        full_name = " ".join(filter(None, [obj.user.first_name, obj.user.last_name])).strip()
        return full_name or obj.user.username or obj.user.email

    def get_identifier_value(self, obj):
        identifier = OrganizationUserIdentifier.objects.filter(
            organization=obj.organization,
            user=obj.user,
            is_active=True,
        ).order_by('-is_primary', 'id').first()
        return getattr(identifier, 'identifier_value', None)

    def get_roles(self, obj):
        assignments = OrganizationUserRole.objects.filter(
            organization=obj.organization,
            user=obj.user,
        ).select_related('role', 'unit', 'audience')
        roles = []
        for assignment in assignments:
            roles.append({
                'name': assignment.role.name,
                'unit_id': assignment.unit_id,
                'audience_id': assignment.audience_id,
            })
        return roles


class UnitListItemSerializer(serializers.ModelSerializer):
    organization_name = serializers.CharField(source='organization.name', read_only=True)
    lifecycle_status = serializers.CharField(source='status', read_only=True)
    total_users = serializers.IntegerField(read_only=True)
    total_audiences = serializers.IntegerField(read_only=True)
    active_sessions = serializers.IntegerField(read_only=True)
    critical_alerts_count = serializers.IntegerField(read_only=True)
    assigned_admin_summary = serializers.SerializerMethodField()
    health_state = serializers.CharField(read_only=True)
    available_actions = serializers.JSONField(read_only=True)

    class Meta:
        model = Unit
        fields = [
            'unit_id',
            'name',
            'short_code',
            'status',
            'lifecycle_status',
            'organization_name',
            'location',
            'city',
            'state_region',
            'country',
            'type',
            'created_at',
            'assigned_admin_summary',
            'total_users',
            'total_audiences',
            'active_sessions',
            'critical_alerts_count',
            'health_state',
            'available_actions',
        ]

    def get_assigned_admin_summary(self, obj):
        admins = getattr(obj, '_assigned_admins_summary', None)
        if admins is not None:
            return admins
        return []


class UnitDetailSerializer(serializers.ModelSerializer):
    organization_name = serializers.CharField(source='organization.name', read_only=True)
    lifecycle_status = serializers.CharField(source='status', read_only=True)
    total_users = serializers.IntegerField(read_only=True)
    total_audiences = serializers.IntegerField(read_only=True)
    active_sessions = serializers.IntegerField(read_only=True)
    critical_alerts_count = serializers.IntegerField(read_only=True)
    health_state = serializers.CharField(read_only=True)
    warnings = serializers.JSONField(read_only=True)
    restrictions = serializers.JSONField(read_only=True)
    assigned_admins = serializers.JSONField(read_only=True)
    action_availability = serializers.JSONField(read_only=True)
    audience_preview = serializers.JSONField(read_only=True)
    links = serializers.JSONField(read_only=True)
    plan_usage = serializers.JSONField(read_only=True)

    class Meta:
        model = Unit
        fields = [
            'unit_id',
            'name',
            'short_code',
            'status',
            'lifecycle_status',
            'type',
            'description',
            'location',
            'city',
            'state_region',
            'country',
            'organization_name',
            'is_active',
            'is_archived',
            'created_at',
            'updated_at',
            'archived_at',
            'archive_reason',
            'total_users',
            'total_audiences',
            'active_sessions',
            'critical_alerts_count',
            'health_state',
            'warnings',
            'restrictions',
            'assigned_admins',
            'action_availability',
            'audience_preview',
            'links',
            'plan_usage',
        ]


class UnitCreateUpdateSerializer(serializers.ModelSerializer):
    assigned_admin_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        required=False,
        allow_empty=True,
        write_only=True,
    )
    last_updated_at = serializers.DateTimeField(required=False, write_only=True)

    class Meta:
        model = Unit
        fields = [
            'unit_id',
            'name',
            'short_code',
            'type',
            'description',
            'location',
            'city',
            'state_region',
            'country',
            'status',
            'assigned_admin_ids',
            'last_updated_at',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ('unit_id', 'created_at', 'updated_at')

    def validate_name(self, value):
        value = (value or '').strip()
        if not value:
            raise serializers.ValidationError('Unit name is required.')
        return value

    def validate_short_code(self, value):
        value = (value or '').strip().upper()
        if not value:
            return None
        if len(value) > 50:
            raise serializers.ValidationError('Short code must be 50 characters or fewer.')
        return value

    def validate_type(self, value):
        if value in (None, ''):
            return value
        return _validate_reference_serializer_value(
            'unit_type',
            value,
            'Unit type',
            allow_blank=True,
        )

    def validate_status(self, value):
        value = (value or 'active').strip().lower()
        if value not in {'draft', 'active', 'archived'}:
            raise serializers.ValidationError('Status must be draft, active, or archived.')
        return value

    def validate(self, attrs):
        attrs = super().validate(attrs)
        organization = self.context.get('organization')
        instance = getattr(self, 'instance', None)
        if organization is None:
            raise serializers.ValidationError({'organization': 'Organization context is required.'})

        name = attrs.get('name', getattr(instance, 'name', None))
        if name:
            queryset = Unit.objects.filter(
                organization=organization,
                name__iexact=name.strip(),
            )
            if instance is not None:
                queryset = queryset.exclude(unit_id=instance.unit_id)
            if queryset.exists():
                raise serializers.ValidationError({'name': 'A unit with this name already exists in the organization.'})

        short_code = attrs.get('short_code', getattr(instance, 'short_code', None))
        if short_code:
            code_queryset = Unit.objects.filter(
                organization=organization,
                short_code__iexact=short_code,
            )
            if instance is not None:
                code_queryset = code_queryset.exclude(unit_id=instance.unit_id)
            if code_queryset.exists():
                raise serializers.ValidationError({'short_code': 'A unit with this short code already exists in the organization.'})

        assigned_admin_ids = attrs.get('assigned_admin_ids')
        if assigned_admin_ids is not None:
            memberships = OrganizationUsers.objects.filter(
                organization=organization,
                user_id__in=set(assigned_admin_ids),
                membership_status='active',
                is_active=True,
            )
            if memberships.count() != len(set(assigned_admin_ids)):
                raise serializers.ValidationError({
                    'assigned_admin_ids': 'Assigned admins must be active organization users in the same organization.'
                })

        target_status = attrs.get('status', getattr(instance, 'status', 'active'))
        existing_admin_count = 0
        if instance is not None:
            existing_admin_count = OrganizationUserRole.objects.filter(
                organization=organization,
                unit=instance,
                role__name='Unit Admin',
            ).count()
        incoming_admin_count = existing_admin_count if assigned_admin_ids is None else len(set(assigned_admin_ids))
        # A tenant must be able to create its first unit before it has any
        # unit-scoped users available to promote. Existing active units still
        # retain the administrator guard during updates/removals.
        if instance is not None and target_status == 'active' and incoming_admin_count < 1:
            raise serializers.ValidationError({
                'assigned_admin_ids': 'At least one unit admin is required before an active unit can be saved.'
            })

        last_updated_at = attrs.pop('last_updated_at', None)
        if instance is not None and last_updated_at is not None and instance.updated_at != last_updated_at:
            raise serializers.ValidationError({
                'last_updated_at': 'This unit has changed since you last loaded it. Refresh and try again.'
            })

        return attrs


class UnitArchiveSerializer(serializers.Serializer):
    reason = serializers.CharField()
    confirm = serializers.BooleanField()
    last_updated_at = serializers.DateTimeField(required=False)

    def validate_reason(self, value):
        value = (value or '').strip()
        if len(value) < 10:
            raise serializers.ValidationError('Archive reason must be at least 10 characters.')
        return value

    def validate_confirm(self, value):
        if value is not True:
            raise serializers.ValidationError('You must explicitly confirm this archive action.')
        return value


class UnitRestoreSerializer(serializers.Serializer):
    confirm = serializers.BooleanField()
    last_updated_at = serializers.DateTimeField(required=False)

    def validate_confirm(self, value):
        if value is not True:
            raise serializers.ValidationError('You must explicitly confirm this restore action.')
        return value


class UnitDeleteSerializer(serializers.Serializer):
    confirm = serializers.BooleanField()
    reason = serializers.CharField(required=False, allow_blank=True)
    last_updated_at = serializers.DateTimeField(required=False)

    def validate_confirm(self, value):
        if value is not True:
            raise serializers.ValidationError('You must explicitly confirm this delete action.')
        return value


class UnitAdminAssignmentSerializer(serializers.Serializer):
    user_id = serializers.IntegerField(min_value=1)


class UnitAdminBulkSerializer(serializers.Serializer):
    user_ids = serializers.ListField(child=serializers.IntegerField(min_value=1))

    def validate_user_ids(self, value):
        deduped = list(dict.fromkeys(value))
        if not deduped:
            raise serializers.ValidationError('Provide at least one user.')
        if len(deduped) > 100:
            raise serializers.ValidationError('Maximum batch size is 100 users.')
        return deduped


class UnitBulkUserAssignSerializer(serializers.Serializer):
    unit_id = serializers.IntegerField(min_value=1)
    user_ids = serializers.ListField(child=serializers.IntegerField(min_value=1))

    def validate_user_ids(self, value):
        deduped = list(dict.fromkeys(value))
        if not deduped:
            raise serializers.ValidationError('Provide at least one user.')
        if len(deduped) > 100:
            raise serializers.ValidationError('Maximum batch size is 100 users.')
        return deduped


class UnitBulkUserMoveSerializer(serializers.Serializer):
    from_unit_id = serializers.IntegerField(min_value=1)
    to_unit_id = serializers.IntegerField(min_value=1)
    user_ids = serializers.ListField(child=serializers.IntegerField(min_value=1))
    remove_from_source_audiences = serializers.BooleanField(default=True)
    reason = serializers.CharField(required=False, allow_blank=True)

    def validate_user_ids(self, value):
        deduped = list(dict.fromkeys(value))
        if not deduped:
            raise serializers.ValidationError('Provide at least one user.')
        if len(deduped) > 100:
            raise serializers.ValidationError('Maximum batch size is 100 users.')
        return deduped

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if attrs['from_unit_id'] == attrs['to_unit_id']:
            raise serializers.ValidationError({'to_unit_id': 'Destination unit must be different from source unit.'})
        return attrs


class OnboardingUnitSetupSerializer(serializers.ModelSerializer):
    class Meta:
        model = Unit
        fields = [
            'unit_id',
            'organization',
            'name',
            'type',
            'description',
            'location',
            'city',
            'state_region',
            'country',
            'is_active',
            'is_archived',
            'created_by',
            'updated_by',
            'created_at',
            'updated_at',
        ]
        read_only_fields = (
            'unit_id',
            'organization',
            'is_active',
            'is_archived',
            'created_by',
            'updated_by',
            'created_at',
            'updated_at',
        )

    def validate_name(self, value):
        value = (value or '').strip()
        if not value:
            raise serializers.ValidationError('Name is required.')
        return value

    def validate_type(self, value):
        if value in (None, ""):
            return value
        return _validate_reference_serializer_value(
            "unit_type",
            value,
            "Unit type",
            allow_blank=True,
        )

    def validate_country(self, value):
        if value in (None, ""):
            return value
        return _validate_reference_serializer_value(
            "country",
            value,
            "Country",
            allow_blank=True,
            store_as="label",
        )

    def validate(self, attrs):
        attrs = super().validate(attrs)
        organization = self.context.get('organization')
        request = self.context.get('request')
        instance = getattr(self, 'instance', None)

        if organization is None and request is not None:
            organization = getattr(request, 'organization', None)
        if organization is None:
            raise serializers.ValidationError({
                'organization': 'Organization context is required.'
            })

        name = attrs.get('name', getattr(instance, 'name', None))
        if name:
            queryset = Unit.objects.filter(
                organization=organization,
                name__iexact=name.strip(),
            )
            if instance is not None:
                queryset = queryset.exclude(unit_id=instance.unit_id)
            if queryset.exists():
                raise serializers.ValidationError({
                    'name': 'A unit with this name already exists in the organization.'
                })

        return attrs


class OrganizationAudienceSerializer(serializers.ModelSerializer):
    def validate_audience_type(self, value):
        return _validate_reference_serializer_value(
            "audience_type",
            value,
            "Audience type",
            require_category=True,
        )

    class Meta:
        model = OrganizationAudience
        fields = '__all__'
        read_only_fields = ('organization',)


class OnboardingAudienceSetupSerializer(serializers.ModelSerializer):
    unit_id = serializers.IntegerField(write_only=True)
    assigned_admin_ids = serializers.ListField(
        child=serializers.IntegerField(),
        required=False,
        allow_empty=True,
        write_only=True,
    )

    class Meta:
        model = OrganizationAudience
        fields = [
            'audience_id',
            'organization',
            'name',
            'audience_type',
            'unit',
            'unit_id',
            'description',
            'expected_member_count',
            'assigned_admin_ids',
            'metadata',
            'is_active',
            'is_archived',
            'created_at',
            'updated_at',
        ]
        read_only_fields = (
            'audience_id',
            'organization',
            'unit',
            'is_active',
            'is_archived',
            'created_at',
            'updated_at',
        )

    def validate_name(self, value):
        value = (value or '').strip()
        if not value:
            raise serializers.ValidationError('Name is required.')
        return value

    def validate_audience_type(self, value):
        return _validate_reference_serializer_value(
            "audience_type",
            value,
            "Audience type",
            require_category=True,
        )

    def validate(self, attrs):
        attrs = super().validate(attrs)
        organization = self.context.get('organization')
        request = self.context.get('request')
        instance = getattr(self, 'instance', None)
        if organization is None and request is not None:
            organization = getattr(request, 'organization', None)
        if organization is None:
            raise serializers.ValidationError({'organization': 'Organization context is required.'})

        unit_id = attrs.get('unit_id')
        resolved_unit = None
        if unit_id is not None:
            resolved_unit = Unit.objects.filter(
                organization=organization,
                unit_id=unit_id,
            ).first()
            if not resolved_unit:
                raise serializers.ValidationError({'unit_id': 'Unit must belong to the resolved organization.'})
        else:
            resolved_unit = getattr(instance, 'unit', None)
            if resolved_unit is None:
                raise serializers.ValidationError({'unit_id': 'Unit is required.'})

        name = attrs.get('name', getattr(instance, 'name', None))
        if name:
            queryset = OrganizationAudience.objects.filter(
                unit=resolved_unit,
                name__iexact=name.strip(),
            )
            if instance is not None:
                queryset = queryset.exclude(audience_id=instance.audience_id)
            if queryset.exists():
                raise serializers.ValidationError({'name': 'An audience with this name already exists in the selected unit.'})

        assigned_admin_ids = attrs.get('assigned_admin_ids', None)
        if assigned_admin_ids is not None:
            memberships = OrganizationUsers.objects.filter(
                organization=organization,
                user_id__in=assigned_admin_ids,
                membership_status='active',
                is_active=True,
            )
            if memberships.count() != len(set(assigned_admin_ids)):
                raise serializers.ValidationError({
                    'assigned_admin_ids': 'Assigned admins must be active organization users in the same organization.'
                })

        attrs['resolved_unit'] = resolved_unit
        return attrs


class ModuleSerializer(serializers.ModelSerializer):
    class Meta:
        model = Modules
        fields = '__all__'


class AttendanceSessionSerializer(serializers.ModelSerializer):

    class Meta:
        model = AttendanceSession
        fields = '__all__'
        read_only_fields = ('organization', 'unit', 'created_by')


class OrganizationModuleSerializer(serializers.ModelSerializer):
    module_name = serializers.CharField(
        source='module.module_name', read_only=True)
    organization_name = serializers.CharField(
        source='organization.name', read_only=True)

    class Meta:
        model = OrganizationModules
        fields = '__all__'


class AudienceMemberSerializer(serializers.ModelSerializer):
    username = serializers.CharField(source='user.username', read_only=True)
    email = serializers.CharField(source='user.email', read_only=True)
    identifier_type = serializers.SerializerMethodField()
    identifier_value = serializers.SerializerMethodField()

    class Meta:
        model = AudienceMember
        fields = '__all__'

    def _get_primary_identifier(self, obj):
        return OrganizationUserIdentifier.objects.filter(
            organization=obj.audience.organization,
            user=obj.user,
            is_active=True,
        ).order_by('-is_primary', 'id').first()

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_identifier_type(self, obj):
        identifier = self._get_primary_identifier(obj)
        return getattr(identifier, 'identifier_type', None)

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_identifier_value(self, obj):
        identifier = self._get_primary_identifier(obj)
        return getattr(identifier, 'identifier_value', None)


class OnboardingAudienceMemberInputSerializer(serializers.Serializer):
    first_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    last_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    email = serializers.EmailField()
    identifier = serializers.CharField(max_length=255, required=False, allow_blank=True)
    identifier_type = serializers.CharField(max_length=100, required=False, allow_blank=True)

    def validate_first_name(self, value):
        return (value or "").strip()

    def validate_last_name(self, value):
        return (value or "").strip()

    def validate_identifier(self, value):
        return (value or "").strip()

    def validate_identifier_type(self, value):
        normalized = (value or "").strip()
        if not normalized:
            return "custom"
        return _validate_reference_serializer_value(
            "attendance_identifier",
            normalized,
            "Identifier type",
        )


class OnboardingAudienceMembersAddSerializer(serializers.Serializer):
    members = OnboardingAudienceMemberInputSerializer(many=True)

    def validate_members(self, value):
        if not value:
            raise serializers.ValidationError("Provide at least one member.")
        return value


class OnboardingAudienceMembersImportSerializer(serializers.Serializer):
    file = serializers.FileField()


class SubscriptionPlanSerializer(serializers.ModelSerializer):

    class Meta:
        model = Plan
        fields = '__all__'


class OrganizationSubscriptionSerializer(serializers.ModelSerializer):

    plan = SubscriptionPlanSerializer(read_only=True)

    class Meta:
        model = OrganizationSubscription
        fields = '__all__'


class CreateSubscriptionSerializer(serializers.Serializer):

    organization_id = serializers.IntegerField()
    plan_id = serializers.CharField()


class RoleSerializer(serializers.ModelSerializer):
    class Meta:
        model = Roles
        fields = '__all__'


class PermissionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Permissions
        fields = '__all__'


class RolePermissionSerializer(serializers.ModelSerializer):
    role_name = serializers.CharField(source='role.role_name', read_only=True)
    permission_name = serializers.CharField(
        source='permission.permission_name', read_only=True)

    class Meta:
        model = RolePermissions
        fields = '__all__'


class PlanSerializer(serializers.ModelSerializer):
    """Serializer for subscription plans"""

    can_suspend = serializers.SerializerMethodField()
    can_delete = serializers.SerializerMethodField()
    status_display = serializers.SerializerMethodField()
    status = serializers.SerializerMethodField()
    modules = serializers.SerializerMethodField()
    features = serializers.SerializerMethodField()
    module_ids = serializers.SerializerMethodField()
    module_count = serializers.SerializerMethodField()

    class Meta:
        model = Plan
        fields = [
            'plan',
            'max_units_allowed',
            'max_users_allowed',
            'amount_monthly',
            'amount_yearly',
            'organization_count',
            'is_active',
            'status',
            'status_display',
            'modules',
            'features',
            'module_ids',
            'module_count',
            'can_suspend',
            'can_delete',
            'created_at',
            'updated_at'
        ]
        read_only_fields = ['organization_count', 'created_at', 'updated_at']

    def _ordered_modules(self, obj, *, order_by="module_name"):
        prefetched_modules = getattr(obj, "_prefetched_objects_cache", {}).get("modules")
        if prefetched_modules is not None:
            return sorted(prefetched_modules, key=lambda module: getattr(module, order_by))
        return obj.modules.order_by(order_by)

    def get_can_suspend(self, obj):
        """Check if plan can be suspended"""
        return obj.can_suspend()

    def get_can_delete(self, obj):
        """Check if plan can be deleted"""
        return obj.can_delete()

    def get_status_display(self, obj):
        """Get human-readable status"""
        return "Active" if obj.is_active else "Suspended"

    def get_status(self, obj):
        return "active" if obj.is_active else "suspended"

    def get_modules(self, obj):
        modules = self._ordered_modules(obj)
        return list(
            {
                'module_id': module.module_id,
                'module_name': module.module_name,
                'description': module.description,
            }
            for module in modules
        )

    def get_features(self, obj):
        modules = self._ordered_modules(obj)
        return list(
            module.module_name
            for module in modules
        )

    def get_module_ids(self, obj):
        modules = self._ordered_modules(obj, order_by='module_id')
        return list(
            module.module_id
            for module in modules
        )

    def get_module_count(self, obj):
        prefetched_modules = getattr(obj, "_prefetched_objects_cache", {}).get("modules")
        if prefetched_modules is not None:
            return len(prefetched_modules)
        return obj.modules.count()


class PlanOptionSerializer(serializers.ModelSerializer):
    id = serializers.CharField(source='plan', read_only=True)
    name = serializers.SerializerMethodField()

    class Meta:
        model = Plan
        fields = ['id', 'name']

    def get_name(self, obj):
        return obj.plan.title()


class PlanCreateSerializer(serializers.ModelSerializer):
    """Serializer for creating new subscription plans"""

    module_ids = serializers.ListField(
        child=serializers.IntegerField(),
        required=False,
        write_only=True
    )

    class Meta:
        model = Plan
        fields = [
            'plan',
            'max_units_allowed',
            'max_users_allowed',
            'amount_monthly',
            'amount_yearly',
            'is_active',
            'module_ids'
        ]

    def validate_plan(self, value):
        """Ensure plan name is lowercase and unique"""
        return value.lower()

    def validate(self, data):
        """Validate pricing"""
        if data.get('amount_monthly', 0) <= 0:
            raise serializers.ValidationError({
                'amount_monthly': 'Monthly amount must be greater than 0'
            })

        if data.get('amount_yearly', 0) <= 0:
            raise serializers.ValidationError({
                'amount_yearly': 'Yearly amount must be greater than 0'
            })

        return data

    def validate_module_ids(self, value):
        modules_count = Modules.objects.filter(
            module_id__in=value
        ).count()

        if modules_count != len(set(value)):
            raise serializers.ValidationError(
                'One or more module_ids are invalid.'
            )

        return list(dict.fromkeys(value))

    def create(self, validated_data):
        module_ids = validated_data.pop('module_ids', [])
        plan = Plan.objects.create(**validated_data)

        if module_ids:
            modules = Modules.objects.filter(module_id__in=module_ids)
            plan.modules.set(modules)

        return plan

    def update(self, instance, validated_data):
        module_ids = validated_data.pop('module_ids', None)

        for attr, value in validated_data.items():
            setattr(instance, attr, value)

        instance.save()

        if module_ids is not None:
            modules = Modules.objects.filter(module_id__in=module_ids)
            instance.modules.set(modules)

        return instance


class PlanListSerializer(serializers.ModelSerializer):
    """Simplified serializer for listing plans"""

    status_display = serializers.SerializerMethodField()

    class Meta:
        model = Plan
        fields = [
            'plan',
            'amount_monthly',
            'amount_yearly',
            'organization_count',
            'is_active',
            'status_display'
        ]

    def get_status_display(self, obj):
        """Get human-readable status"""
        return "Active" if obj.is_active else "Suspended"


class BillingSerializer(serializers.ModelSerializer):
    """Enhanced billing serializer with organization details and formatted dates"""

    # Read-only fields for display
    organization_name = serializers.SerializerMethodField()
    plan_name = serializers.CharField(source='plan.plan', read_only=True)
    last_payment_formatted = serializers.SerializerMethodField()
    next_due_formatted = serializers.SerializerMethodField()
    billing_cycle_display = serializers.CharField(
        source='get_billing_cycle_display', read_only=True)

    class Meta:
        model = Billing
        fields = [
            'billing_id',
            'organization',
            'organization_name',
            'plan',
            'plan_name',
            'amount',
            'payment_status',
            'payment_method',
            'billing_date_dt',
            'last_payment_date',
            'next_billing_date',
            'billing_cycle',
            'billing_cycle_display',
            'last_payment_formatted',
            'next_due_formatted',
        ]
        read_only_fields = [
            'billing_id',
            'organization_name',
            'plan_name',
            'last_payment_formatted',
            'next_due_formatted',
            'billing_cycle_display'
        ]

    def get_organization_name(self, obj):
        """Get organization name"""
        return obj.organization.name if obj.organization else None

    def get_last_payment_formatted(self, obj):
        """Format last payment date as 'Oct 22, 2025'"""
        if not obj.last_payment_date:
            return None

        try:
            # Parse the datetime string
            date_obj = datetime.fromisoformat(
                obj.last_payment_date.replace('Z', '+00:00'))
            # Format as "Oct 22, 2025"
            return date_obj.strftime('%b %d, %Y')
        except (ValueError, AttributeError):
            return obj.last_payment_date

    def get_next_due_formatted(self, obj):
        """Format next billing date as 'Nov 22, 2025'"""
        if not obj.next_billing_date:
            return None

        try:
            # next_billing_date is already a date object
            return obj.next_billing_date.strftime('%b %d, %Y')
        except (ValueError, AttributeError):
            return str(obj.next_billing_date)

    def validate_plan(self, value):
        """Validate that the plan exists and is active"""
        if not value.is_active:
            raise serializers.ValidationError(
                f"The '{value.plan}' plan is currently suspended and unavailable."
            )
        return value


class BillingListSerializer(serializers.ModelSerializer):
    """Simplified serializer for list view"""

    organization_name = serializers.CharField(
        source='organization.name', read_only=True)
    plan_name = serializers.CharField(source='plan.plan', read_only=True)
    last_payment_formatted = serializers.SerializerMethodField()
    next_due_formatted = serializers.SerializerMethodField()
    billing_cycle_display = serializers.CharField(
        source='get_billing_cycle_display', read_only=True)

    class Meta:
        model = Billing
        fields = [
            'billing_id',
            'organization_name',
            'plan_name',
            'amount',
            'payment_status',
            'billing_cycle',
            'billing_cycle_display',
            'last_payment_formatted',
            'next_due_formatted',
        ]

    def get_last_payment_formatted(self, obj):
        """Format last payment date"""
        if not obj.last_payment_date:
            return None
        try:
            date_obj = datetime.fromisoformat(
                obj.last_payment_date.replace('Z', '+00:00'))
            return date_obj.strftime('%b %d, %Y')
        except (ValueError, AttributeError):
            return obj.last_payment_date

    def get_next_due_formatted(self, obj):
        """Format next billing date"""
        if not obj.next_billing_date:
            return None
        try:
            return obj.next_billing_date.strftime('%b %d, %Y')
        except (ValueError, AttributeError):
            return str(obj.next_billing_date)


class BillingCreateSerializer(serializers.ModelSerializer):
    """Serializer for creating new billing records"""

    class Meta:
        model = Billing
        fields = [
            'organization',
            'plan',
            'payment_status',
            'payment_method',
            'billing_cycle',
        ]

    def validate_plan(self, value):
        """Validate that the plan exists and is active"""
        if not value.is_active:
            raise serializers.ValidationError(
                f"The '{value.plan}' plan is currently suspended and unavailable."
            )
        return value

    def create(self, validated_data):
        """
        Auto-calculate amount and next billing date when creating a new billing record
        """
        from django.utils import timezone
        from dateutil.relativedelta import relativedelta

        billing = Billing(**validated_data)

        # Auto-set amount based on plan and billing cycle
        plan = validated_data['plan']
        if billing.billing_cycle == 'monthly':
            billing.amount = plan.amount_monthly
        elif billing.billing_cycle == 'yearly':
            billing.amount = plan.amount_yearly
        else:
            billing.amount = plan.amount_monthly  # Default

        # Set billing_date_dt to now
        now = timezone.now()
        billing.billing_date_dt = now.isoformat()

        # If status is paid, set last_payment_date and calculate next_billing_date
        if billing.payment_status == 'paid':
            billing.last_payment_date = now.isoformat()

            # Calculate next billing date based on cycle
            if billing.billing_cycle == 'monthly':
                next_date = now + relativedelta(months=1)
            elif billing.billing_cycle == 'yearly':
                next_date = now + relativedelta(years=1)
            else:
                next_date = now + relativedelta(months=1)  # Default

            billing.next_billing_date = next_date.date()

        billing.save()
        return billing


class NotificationSerializer(serializers.ModelSerializer):
    username = serializers.CharField(source='user.username', read_only=True)

    class Meta:
        model = Notifications
        fields = '__all__'
        read_only_fields = ['notification_id', 'created_at']

    def create(self, validated_data):
        validated_data['created_at'] = timezone.now().isoformat()
        return super().create(validated_data)


class ActivityLogSerializer(serializers.ModelSerializer):
    username = serializers.CharField(source='user.username', read_only=True)

    class Meta:
        model = ActivityLogs
        fields = '__all__'
        read_only_fields = ['log_id', 'timestamp']

    def create(self, validated_data):
        validated_data['timestamp'] = timezone.now().isoformat()
        return super().create(validated_data)


class InvitationSerializer(serializers.ModelSerializer):
    organization_name = serializers.CharField(
        source='organization.name', read_only=True)
    invited_by_username = serializers.CharField(
        source='invited_by.username', read_only=True)
    invited_role_name = serializers.CharField(
        source='invited_role.name', read_only=True)
    invited_unit_name = serializers.CharField(
        source='invited_unit.name', read_only=True)
    invited_audience_name = serializers.CharField(
        source='invited_audience.name', read_only=True)

    class Meta:
        model = Invitations
        fields = '__all__'
        read_only_fields = [
            'invite_id',
            'status',
            'token',
            'accepted_at',
            'declined_at',
            'revoked_at',
            'revoked_by',
            'created_at',
            'updated_at',
        ]


class InvitationCreateSerializer(serializers.Serializer):
    organization_id = serializers.IntegerField()
    invited_email = serializers.EmailField()
    invited_role_id = serializers.IntegerField()
    invited_unit_id = serializers.IntegerField(required=False, allow_null=True)
    invited_audience_id = serializers.IntegerField(required=False, allow_null=True)
    expires_in_days = serializers.IntegerField(required=False, min_value=1, max_value=30, default=7)

    def validate_invited_role_id(self, value):
        if not OrganizationRole.objects.filter(pk=value).exists():
            raise serializers.ValidationError('Invited role not found.')
        return value


class OnboardingAdminInviteSerializer(serializers.Serializer):
    invited_email = serializers.EmailField()
    invited_role_id = serializers.IntegerField()
    invited_unit_id = serializers.IntegerField(required=False, allow_null=True)
    invited_audience_id = serializers.IntegerField(required=False, allow_null=True)
    message = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    expires_in_days = serializers.IntegerField(required=False, min_value=1, max_value=30, default=7)

    def validate_invited_role_id(self, value):
        if not OrganizationRole.objects.filter(pk=value).exists():
            raise serializers.ValidationError("Invited role not found.")
        return value


class OnboardingAdminInviteSkipSerializer(serializers.Serializer):
    reason = serializers.CharField(required=False, allow_blank=False)


class RegistrationVerificationSendSerializer(serializers.Serializer):
    email = serializers.EmailField()
    organization_name = serializers.CharField(max_length=255)
    subdomain = serializers.CharField(max_length=255)

    def validate_organization_name(self, value):
        value = (value or "").strip()
        if not value:
            raise serializers.ValidationError("Organization name is required.")
        return value

    def validate_subdomain(self, value):
        normalized = normalize_subdomain(value)
        format_error = validate_subdomain_format(normalized)
        if format_error:
            raise serializers.ValidationError(format_error)
        if is_reserved_subdomain(normalized):
            raise serializers.ValidationError("This subdomain is reserved and cannot be used.")
        return normalized


class RegistrationVerificationCodeSerializer(serializers.Serializer):
    email = serializers.EmailField()
    code = serializers.CharField(min_length=6, max_length=6)

    def validate_code(self, value):
        normalized = (value or "").strip()
        if not normalized.isdigit() or len(normalized) != 6:
            raise serializers.ValidationError("Code must be a 6-digit string.")
        return normalized


class InvitationAcceptSerializer(serializers.Serializer):
    token = serializers.CharField()
    first_name = serializers.CharField(required=False, allow_blank=False, max_length=150)
    last_name = serializers.CharField(required=False, allow_blank=False, max_length=150)
    username = serializers.CharField(required=False, allow_blank=False, max_length=255)
    password = serializers.CharField(required=False, write_only=True, min_length=8)
    password_confirm = serializers.CharField(required=False, write_only=True)

    def validate(self, attrs):
        password = attrs.get('password')
        password_confirm = attrs.get('password_confirm')

        if password or password_confirm:
            if password != password_confirm:
                raise serializers.ValidationError({
                    'password_confirm': "Passwords don't match"
                })
            try:
                validate_password(password)
            except DjangoValidationError as exc:
                raise serializers.ValidationError({
                    'password': list(exc.messages)
                })

        return attrs


class OrganizationOnboardingStepSerializer(serializers.ModelSerializer):
    completed_by_email = serializers.CharField(source='completed_by.email', read_only=True)
    skipped_by_email = serializers.CharField(source='skipped_by.email', read_only=True)

    class Meta:
        model = OrganizationOnboardingStep
        fields = '__all__'


class OrganizationOnboardingSerializer(serializers.ModelSerializer):
    organization_name = serializers.CharField(source='organization.name', read_only=True)
    started_by_email = serializers.CharField(source='started_by.email', read_only=True)
    completed_by_email = serializers.CharField(source='completed_by.email', read_only=True)
    steps = OrganizationOnboardingStepSerializer(many=True, read_only=True)

    class Meta:
        model = OrganizationOnboarding
        fields = '__all__'


class OrganizationRoleOptionSerializer(serializers.ModelSerializer):
    role_id = serializers.IntegerField(source="id", read_only=True)

    class Meta:
        model = OrganizationRole
        fields = [
            "role_id",
            "name",
        ]


class OnboardingStepMutationSerializer(serializers.Serializer):
    metadata = serializers.JSONField(required=False)
    reason = serializers.CharField(required=False, allow_blank=False)


class OrganizationProfileOnboardingSerializer(serializers.ModelSerializer):
    logo = serializers.FileField(required=False, allow_null=True)

    class Meta:
        model = Organizations
        fields = [
            "organization_id",
            "name",
            "organization_type",
            "industry_sector",
            "official_email",
            "country",
            "city",
            "subdomain",
            "slug",
            "logo",
            "timezone",
            "phone",
            "address",
            "status",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "organization_id",
            "slug",
            "status",
            "created_at",
            "updated_at",
        ]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        logo = getattr(instance, "logo", None)
        if not logo:
            data["logo"] = None
            return data

        logo_url = getattr(logo, "url", None)
        if not logo_url:
            data["logo"] = None
            return data

        public_base_url = getattr(settings, "BACKEND_PUBLIC_BASE_URL", "").strip()
        request = self.context.get("request")
        if public_base_url:
            data["logo"] = urljoin(f"{public_base_url.rstrip('/')}/", logo_url.lstrip("/"))
        elif request is not None:
            try:
                data["logo"] = request.build_absolute_uri(logo_url)
            except Exception:
                data["logo"] = logo_url
        else:
            data["logo"] = logo_url
        return data

    def validate_name(self, value):
        value = (value or "").strip()
        if not value:
            raise serializers.ValidationError("Name is required.")
        return value

    def validate_logo(self, value):
        if value in (None, ""):
            return None

        filename = getattr(value, "name", "") or ""
        extension = os.path.splitext(filename)[1].lower()
        if extension not in ORGANIZATION_LOGO_ALLOWED_EXTENSIONS:
            raise serializers.ValidationError(
                "Logo must be a PNG or JPEG file."
            )

        file_size = getattr(value, "size", None)
        if file_size is not None and file_size > ORGANIZATION_LOGO_MAX_BYTES:
            raise serializers.ValidationError(
                "Logo must be 2MB or smaller."
            )

        current_position = value.tell() if hasattr(value, "tell") else None
        header = value.read(8)
        if hasattr(value, "seek"):
            value.seek(current_position or 0)

        if not any(header.startswith(signature) for signature in ORGANIZATION_LOGO_ALLOWED_SIGNATURES):
            raise serializers.ValidationError(
                "Uploaded logo is not a valid PNG or JPEG image."
            )

        return value

    def validate_organization_type(self, value):
        return _validate_reference_serializer_value(
            "organization_type",
            value,
            "Organization type",
            store_as="label",
        )

    def validate_industry_sector(self, value):
        if value in (None, ""):
            return value
        return _validate_reference_serializer_value(
            "industry_sector",
            value,
            "Industry sector",
            allow_blank=True,
            store_as="label",
        )

    def validate_country(self, value):
        if value in (None, ""):
            return value
        return _validate_reference_serializer_value(
            "country",
            value,
            "Country",
            allow_blank=True,
            store_as="label",
        )

    def validate_timezone(self, value):
        if value in (None, ""):
            return value
        return _validate_reference_serializer_value(
            "timezone",
            value,
            "Timezone",
            allow_blank=True,
        )

    def validate_subdomain(self, value):
        normalized = slugify((value or "").strip()).lower()
        if not normalized:
            raise serializers.ValidationError("Subdomain is required.")
        return normalized

    def validate(self, attrs):
        attrs = super().validate(attrs)
        instance = getattr(self, "instance", None)
        is_platform_admin = bool(self.context.get("is_platform_admin"))

        resolved_name = attrs.get("name", getattr(instance, "name", None))
        resolved_org_type = attrs.get(
            "organization_type",
            getattr(instance, "organization_type", None),
        )
        resolved_subdomain = attrs.get("subdomain", getattr(instance, "subdomain", None))

        if not resolved_name:
            raise serializers.ValidationError({"name": "Name is required."})
        if hasattr(Organizations, "organization_type") and not resolved_org_type:
            raise serializers.ValidationError({
                "organization_type": "Organization type is required."
            })

        if instance and "subdomain" in attrs and attrs["subdomain"] != instance.subdomain:
            onboarding = getattr(instance, "onboarding", None)
            if (
                onboarding
                and onboarding.status == OrganizationOnboarding.STATUS_COMPLETED
                and not is_platform_admin
            ):
                raise serializers.ValidationError({
                    "subdomain": "Subdomain cannot be changed after onboarding is completed."
                })

        if resolved_subdomain:
            subdomain_qs = Organizations.objects.exclude(
                organization_id=getattr(instance, "organization_id", None)
            ).filter(subdomain=resolved_subdomain)
            if subdomain_qs.exists():
                raise serializers.ValidationError({
                    "subdomain": "An organization with this subdomain already exists."
                })

        next_slug = _generate_unique_organization_slug(
            resolved_name,
            resolved_subdomain,
            getattr(instance, "organization_id", None),
        )
        slug_qs = Organizations.objects.exclude(
            organization_id=getattr(instance, "organization_id", None)
        ).filter(slug=next_slug)
        if slug_qs.exists():
            raise serializers.ValidationError({
                "name": "This organization name would conflict with an existing slug."
            })

        attrs["slug"] = next_slug
        return attrs

    def update(self, instance, validated_data):
        slug = validated_data.pop("slug", None)
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        if slug:
            instance.slug = slug
        instance.save()
        return instance


class OrganizationOnboardingReviewSerializer(serializers.Serializer):
    organization = OrganizationProfileOnboardingSerializer()
    primary_admin = serializers.JSONField()
    subscription = serializers.JSONField()
    onboarding = OrganizationOnboardingSerializer()
    unit_count = serializers.IntegerField()
    audience_count = serializers.IntegerField()
    invited_admin_count = serializers.IntegerField()
    pending_admin_invite_count = serializers.IntegerField()
    accepted_admin_invite_count = serializers.IntegerField()
    revoked_admin_invite_count = serializers.IntegerField()
    admin_invites_skipped = serializers.BooleanField()
    blocking_issues = serializers.ListField(child=serializers.JSONField())
    can_launch = serializers.BooleanField()


class TenantAuditLogSerializer(serializers.ModelSerializer):
    actor_user_email = serializers.CharField(source='actor_user.email', read_only=True)
    organization_name = serializers.CharField(source='organization.name', read_only=True)
    unit_name = serializers.CharField(source='unit.name', read_only=True)
    audience_name = serializers.CharField(source='audience.name', read_only=True)

    class Meta:
        model = TenantAuditLog
        fields = '__all__'


class PlatformAuditLogSerializer(serializers.ModelSerializer):
    actor_user_email = serializers.CharField(source='actor_user.email', read_only=True)
    organization_name = serializers.CharField(source='organization.name', read_only=True)

    class Meta:
        model = PlatformAuditLog
        fields = '__all__'


class ReportSerializer(serializers.ModelSerializer):
    generated_by_username = serializers.CharField(
        source='generated_by.username', read_only=True)
    reviewed_by_username = serializers.CharField(
        source='reviewed_by.username', read_only=True, allow_null=True)

    safe_failure_message = serializers.SerializerMethodField()
    unit_name = serializers.CharField(source='unit.name', read_only=True, allow_null=True)
    audience_name = serializers.CharField(source='audience.name', read_only=True, allow_null=True)

    class Meta:
        model = Reports
        # Deliberately omit storage keys, job errors, idempotency keys, and tenant ids.
        fields = ['report_id', 'name', 'report_type', 'description', 'scope', 'unit', 'audience',
                  'filters', 'requested_format', 'status', 'file_name', 'expires_at', 'completed_at', 'unit_name', 'audience_name',
                  'created_at', 'generated_by', 'generated_by_username', 'reviewed_by',
                  'reviewed_by_username', 'safe_failure_message']
        read_only_fields = fields

    def get_safe_failure_message(self, obj):
        return "We couldn't generate this report. Please try again." if obj.status == 'failed' else None


class ReportRequestSerializer(serializers.Serializer):
    report_type = serializers.ChoiceField(choices=[value for value, _ in Reports.REPORT_TYPES])
    scope = serializers.ChoiceField(choices=[value for value, _ in Reports.SCOPE_CHOICES])
    name = serializers.CharField(max_length=255, required=False, allow_blank=False)
    unit_id = serializers.IntegerField(required=False, min_value=1)
    audience_id = serializers.IntegerField(required=False, min_value=1)
    start_date = serializers.DateField(required=False, allow_null=True)
    end_date = serializers.DateField(required=False, allow_null=True)
    requested_format = serializers.ChoiceField(choices=['csv'], required=False, default='csv')


class ReportAudienceListSerializer(serializers.Serializer):
    audience_id = serializers.IntegerField()
    name = serializers.CharField()
    unit_id = serializers.IntegerField()
    unit_name = serializers.CharField(source='unit.name')


class SupportTicketSerializer(serializers.ModelSerializer):
    username = serializers.CharField(source='user.username', read_only=True)
    resolved_by_username = serializers.CharField(
        source='resolved_by.username', read_only=True, allow_null=True)

    class Meta:
        model = SupportTickets
        fields = '__all__'
        read_only_fields = ['ticket_id', 'created_at']

    def create(self, validated_data):
        validated_data['created_at'] = timezone.now().isoformat()
        validated_data['status'] = 'open'
        return super().create(validated_data)


class LoginSessionSerializer(serializers.ModelSerializer):
    username = serializers.CharField(source='user.username', read_only=True)

    class Meta:
        model = LoginSessions
        fields = '__all__'
        read_only_fields = ['session_id']


class TwoFactorAuthSerializer(serializers.ModelSerializer):
    class Meta:
        model = TwoFactorAuth
        fields = '__all__'
        read_only_fields = ['tfa_id', 'created_at']
        extra_kwargs = {'secret_key': {'write_only': True}}


class PasswordResetRequestSerializer(serializers.ModelSerializer):
    class Meta:
        model = PasswordResetRequests
        fields = '__all__'
        read_only_fields = ['reset_id']


class SettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = Settings
        fields = '__all__'


class SystemHealthSerializer(serializers.ModelSerializer):
    class Meta:
        model = SystemHealth
        fields = '__all__'


class SystemConfigurationSerializer(serializers.ModelSerializer):
    class Meta:
        model = SystemConfigurations
        fields = '__all__'


class OrganizationConfigurationSerializer(serializers.ModelSerializer):
    organization_name = serializers.CharField(
        source='organization.name', read_only=True)

    class Meta:
        model = OrganizationConfigurations
        fields = '__all__'


class OrganizationUserSerializer(serializers.ModelSerializer):
    username = serializers.CharField(source='user.username', read_only=True)
    email = serializers.CharField(source='user.email', read_only=True)
    organization_name = serializers.CharField(
        source='organization.name', read_only=True)

    class Meta:
        model = OrganizationUsers
        fields = '__all__'
