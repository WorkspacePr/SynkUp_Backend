from rest_framework import serializers
from .models import (AttendanceSession, UserProfile, Users, Organizations,
                     Unit, OrganizationAudience, Modules, OrganizationModules,
                     Roles, Permissions, Plan, RolePermissions, Billing,
                     Notifications, ActivityLogs, Invitations, Reports,
                     LoginSessions, SupportTickets, TwoFactorAuth, PasswordResetRequests,
                     SystemHealth, SystemConfigurations, Settings, OrganizationConfigurations, OrganizationUsers)
from django.contrib.auth import authenticate
from django.utils import timezone
from datetime import datetime
from dateutil.relativedelta import relativedelta


class UserProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = UserProfile
        fields = '__all__'


class UserSerializer(serializers.ModelSerializer):
    profile = UserProfileSerializer(source='userprofile', read_only=True)

    class Meta:
        model = Users
        fields = ['user_id', 'username', 'email', 'is_active', 'is_verified',
                  'created_at', 'updated_at', 'profile']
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


class UnitSerializer(serializers.ModelSerializer):

    class Meta:
        model = Unit
        fields = '__all__'
        read_only_fields = ('organization',)


class OrganizationAudienceSerializer(serializers.ModelSerializer):
    class Meta:
        model = OrganizationAudience
        fields = '__all__'
        read_only_fields = ('organization',)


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

    class Meta:
        model = Plan
        fields = [
            'plan',
            'amount_monthly',
            'amount_yearly',
            'organization_count',
            'is_active',
            'status_display',
            'can_suspend',
            'can_delete',
            'created_at',
            'updated_at'
        ]
        read_only_fields = ['organization_count', 'created_at', 'updated_at']

    def get_can_suspend(self, obj):
        """Check if plan can be suspended"""
        return obj.can_suspend()

    def get_can_delete(self, obj):
        """Check if plan can be deleted"""
        return obj.can_delete()

    def get_status_display(self, obj):
        """Get human-readable status"""
        return "Active" if obj.is_active else "Suspended"


class PlanCreateSerializer(serializers.ModelSerializer):
    """Serializer for creating new subscription plans"""

    class Meta:
        model = Plan
        fields = [
            'plan',
            'amount_monthly',
            'amount_yearly',
            'is_active'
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

    class Meta:
        model = Invitations
        fields = '__all__'
        read_only_fields = ['invite_id', 'created_at']

    def create(self, validated_data):
        validated_data['created_at'] = timezone.now().isoformat()
        validated_data['status'] = 'pending'
        return super().create(validated_data)


class ReportSerializer(serializers.ModelSerializer):
    generated_by_username = serializers.CharField(
        source='generated_by.username', read_only=True)
    reviewed_by_username = serializers.CharField(
        source='reviewed_by.username', read_only=True, allow_null=True)

    class Meta:
        model = Reports
        fields = '__all__'
        read_only_fields = ['report_id', 'created_at']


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
