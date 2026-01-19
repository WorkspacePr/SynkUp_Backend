from rest_framework import serializers
from .models import *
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
    role_name = serializers.CharField(source='role.role_name', read_only=True)
    
    class Meta:
        model = Users
        fields = ['user_id', 'username', 'email', 'is_active', 'is_verified', 
                  'created_at', 'updated_at', 'role', 'role_name', 'profile']
        read_only_fields = ['user_id', 'created_at']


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
        validated_data['created_at'] = timezone.now().isoformat()
        validated_data['password_hash'] = ''
        user = Users.objects.create(**validated_data)
        user.set_password(password)
        user.save()
        
        # Create user profile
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
            raise serializers.ValidationError('Must include email and password')
        
        return data


class OrganizationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Organizations
        fields = '__all__'
        read_only_fields = ['organization_id', 'created_at']
    
    def create(self, validated_data):
        validated_data['created_at'] = timezone.now().isoformat()
        return super().create(validated_data)


class DepartmentSerializer(serializers.ModelSerializer):
    organization_name = serializers.CharField(source='organization.name', read_only=True)
    
    class Meta:
        model = Departments
        fields = '__all__'


class TeamSerializer(serializers.ModelSerializer):
    department_name = serializers.CharField(source='department.department_name', read_only=True)
    
    class Meta:
        model = Teams
        fields = '__all__'


class ModuleSerializer(serializers.ModelSerializer):
    class Meta:
        model = Modules
        fields = '__all__'


class OrganizationModuleSerializer(serializers.ModelSerializer):
    module_name = serializers.CharField(source='module.module_name', read_only=True)
    organization_name = serializers.CharField(source='organization.name', read_only=True)
    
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
    permission_name = serializers.CharField(source='permission.permission_name', read_only=True)
    
    class Meta:
        model = RolePermissions
        fields = '__all__'


class BillingSerializer(serializers.ModelSerializer):
    """Enhanced billing serializer with organization details and calculated fields"""
    
    # Read-only fields for display
    organization_name = serializers.SerializerMethodField()
    last_payment = serializers.SerializerMethodField()
    next_due = serializers.SerializerMethodField()
    
    class Meta:
        model = Billing
        fields = [
            'billing_id',
            'organization',
            'organization_name',
            'plan_name',
            'amount',
            'payment_status',
            'payment_method',
            'billing_date',
            'billing_date_dt',
            'last_payment',
            'next_due'
        ]
        read_only_fields = ['billing_id', 'organization_name', 'last_payment', 'next_due']
    
    def get_organization_name(self, obj):
        """Get organization name"""
        return obj.organization.name if obj.organization else None
    
    def get_last_payment(self, obj):
        """Format last payment date as 'Oct 22, 2025'"""
        if not obj.billing_date_dt:
            return None
        
        try:
            # Parse the datetime string
            date_obj = datetime.fromisoformat(obj.billing_date_dt.replace('Z', '+00:00'))
            # Format as "Oct 22, 2025"
            return date_obj.strftime('%b %d, %Y')
        except (ValueError, AttributeError):
            return obj.billing_date  # Fallback to raw date
    
    def get_next_due(self, obj):
        """Calculate next due date (assumes monthly billing cycle)"""
        if not obj.billing_date_dt:
            return None
        
        try:
            # Parse the datetime string
            date_obj = datetime.fromisoformat(obj.billing_date_dt.replace('Z', '+00:00'))
            
            # Add 1 month (you can make this configurable based on plan)
            next_due_date = date_obj + relativedelta(months=1)
            
            # Format as "Nov 22, 2025"
            return next_due_date.strftime('%b %d, %Y')
        except (ValueError, AttributeError):
            return None


class BillingListSerializer(serializers.ModelSerializer):
    """Simplified serializer for list view"""
    
    organization_name = serializers.CharField(source='organization.name', read_only=True)
    last_payment = serializers.SerializerMethodField()
    next_due = serializers.SerializerMethodField()
    
    class Meta:
        model = Billing
        fields = [
            'billing_id',
            'organization_name',
            'plan_name',
            'amount',
            'payment_status',
            'last_payment',
            'next_due'
        ]
    
    def get_last_payment(self, obj):
        """Format last payment date"""
        if not obj.billing_date_dt:
            return None
        try:
            date_obj = datetime.fromisoformat(obj.billing_date_dt.replace('Z', '+00:00'))
            return date_obj.strftime('%b %d, %Y')
        except (ValueError, AttributeError):
            return obj.billing_date
    
    def get_next_due(self, obj):
        """Calculate next due date"""
        if not obj.billing_date_dt:
            return None
        try:
            date_obj = datetime.fromisoformat(obj.billing_date_dt.replace('Z', '+00:00'))
            next_due_date = date_obj + relativedelta(months=1)
            return next_due_date.strftime('%b %d, %Y')
        except (ValueError, AttributeError):
            return None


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
    organization_name = serializers.CharField(source='organization.name', read_only=True)
    invited_by_username = serializers.CharField(source='invited_by.username', read_only=True)
    
    class Meta:
        model = Invitations
        fields = '__all__'
        read_only_fields = ['invite_id', 'created_at']
    
    def create(self, validated_data):
        validated_data['created_at'] = timezone.now().isoformat()
        validated_data['status'] = 'pending'
        return super().create(validated_data)


class ReportSerializer(serializers.ModelSerializer):
    generated_by_username = serializers.CharField(source='generated_by.username', read_only=True)
    reviewed_by_username = serializers.CharField(source='reviewed_by.username', read_only=True, allow_null=True)
    
    class Meta:
        model = Reports
        fields = '__all__'
        read_only_fields = ['report_id', 'created_at']


class SupportTicketSerializer(serializers.ModelSerializer):
    username = serializers.CharField(source='user.username', read_only=True)
    resolved_by_username = serializers.CharField(source='resolved_by.username', read_only=True, allow_null=True)
    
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
    organization_name = serializers.CharField(source='organization.name', read_only=True)
    
    class Meta:
        model = OrganizationConfigurations
        fields = '__all__'


class OrganizationUserSerializer(serializers.ModelSerializer):
    username = serializers.CharField(source='user.username', read_only=True)
    email = serializers.CharField(source='user.email', read_only=True)
    organization_name = serializers.CharField(source='organization.name', read_only=True)
    
    class Meta:
        model = OrganizationUsers
        fields = '__all__'