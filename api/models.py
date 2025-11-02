from django.db import models
from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.utils import timezone
import uuid


class UserManager(BaseUserManager):
    def create_user(self, email, password=None, **extra_fields):
        if not email:
            raise ValueError('Email is required')
        email = self.normalize_email(email)
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)
        return self.create_user(email, password, **extra_fields)


class Users(AbstractBaseUser, PermissionsMixin):
    user_id = models.BigAutoField(primary_key=True)
    username = models.CharField(max_length=255, unique=True)
    email = models.CharField(max_length=255, unique=True)
    password_hash = models.CharField(max_length=255)
    is_active = models.BooleanField(default=True)
    is_verified = models.BooleanField(default=False)
    created_at = models.CharField(max_length=255)
    updated_at = models.CharField(max_length=255, blank=True, null=True)
    role = models.ForeignKey('Roles', on_delete=models.SET_NULL, null=True, blank=True)
    
    is_staff = models.BooleanField(default=False)
    
    objects = UserManager()
    
    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = ['username']
    
    class Meta:
        db_table = 'users'


class UserProfile(models.Model):
    profile_id = models.BigAutoField(primary_key=True)
    user = models.OneToOneField(Users, on_delete=models.CASCADE)
    full_name = models.CharField(max_length=255, blank=True, null=True)
    bio = models.TextField(blank=True, null=True)
    avatar_url = models.CharField(max_length=255, blank=True, null=True)
    contact_number = models.CharField(max_length=50, blank=True, null=True)
    address = models.CharField(max_length=255, blank=True, null=True)
    
    class Meta:
        db_table = 'user_profile'


class Organizations(models.Model):
    organization_id = models.BigAutoField(primary_key=True)
    name = models.CharField(max_length=255)
    email = models.CharField(max_length=255, blank=True, null=True)
    phone = models.CharField(max_length=255, blank=True, null=True)
    address = models.CharField(max_length=255, blank=True, null=True)
    industry_type = models.CharField(max_length=255, blank=True, null=True)
    created_at = models.CharField(max_length=255)
    updated_at = models.CharField(max_length=255, blank=True, null=True)
    
    class Meta:
        db_table = 'organizations'


class OrganizationUsers(models.Model):
    organization = models.ForeignKey(Organizations, on_delete=models.CASCADE)
    user = models.ForeignKey(Users, on_delete=models.CASCADE)
    role_in_org = models.CharField(max_length=255, blank=True, null=True)
    
    class Meta:
        db_table = 'organization_users'
        unique_together = ('organization', 'user')


class Departments(models.Model):
    department_id = models.BigAutoField(primary_key=True)
    organization = models.ForeignKey(Organizations, on_delete=models.CASCADE)
    department_name = models.CharField(max_length=255)
    description = models.CharField(max_length=255, blank=True, null=True)
    
    class Meta:
        db_table = 'departments'


class Teams(models.Model):
    team_id = models.BigAutoField(primary_key=True)
    department = models.ForeignKey(Departments, on_delete=models.CASCADE)
    team_name = models.CharField(max_length=255)
    description = models.CharField(max_length=255, blank=True, null=True)
    
    class Meta:
        db_table = 'teams'


class Modules(models.Model):
    module_id = models.IntegerField(primary_key=True)
    module_name = models.CharField(max_length=255)
    description = models.TextField(blank=True, null=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        db_table = 'modules'


class OrganizationModules(models.Model):
    organization = models.ForeignKey(Organizations, on_delete=models.CASCADE)
    module = models.ForeignKey(Modules, on_delete=models.CASCADE)
    is_enabled = models.BooleanField(default=True)
    config_json = models.JSONField(blank=True, null=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        db_table = 'organization_modules'
        unique_together = ('organization', 'module')


class SystemHealth(models.Model):
    health_id = models.BigAutoField(primary_key=True)
    service_name = models.CharField(max_length=255)
    status = models.CharField(max_length=255)
    last_checked = models.CharField(max_length=255)
    uptime_percentage = models.FloatField(blank=True, null=True)
    
    class Meta:
        db_table = 'system_health'


class SystemConfigurations(models.Model):
    config_id = models.IntegerField(primary_key=True)
    key = models.CharField(max_length=255, unique=True)
    value = models.TextField()
    description = models.TextField(blank=True, null=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        db_table = 'system_configurations'


class OrganizationConfigurations(models.Model):
    config_id = models.IntegerField(primary_key=True)
    organization = models.ForeignKey(Organizations, on_delete=models.CASCADE)
    key = models.CharField(max_length=255)
    value = models.TextField()
    description = models.TextField(blank=True, null=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        db_table = 'organization_configurations'
        unique_together = ('organization', 'key')


class OrganizationReports(models.Model):
    organization = models.ForeignKey(Organizations, on_delete=models.CASCADE)
    report = models.ForeignKey('Reports', on_delete=models.CASCADE)
    
    class Meta:
        db_table = 'organization_reports'
        unique_together = ('organization', 'report')


class Billing(models.Model):
    billing_id = models.BigAutoField(primary_key=True)
    organization = models.ForeignKey(Organizations, on_delete=models.CASCADE)
    plan_name = models.CharField(max_length=100, blank=True, null=True)
    amount = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    payment_status = models.CharField(max_length=50, blank=True, null=True)
    payment_method = models.CharField(max_length=50, blank=True, null=True)
    billing_date = models.CharField(max_length=50, blank=True, null=True)
    billing_date_dt = models.CharField(max_length=255, blank=True, null=True)
    
    class Meta:
        db_table = 'billing'


class Notifications(models.Model):
    notification_id = models.IntegerField(primary_key=True)
    user = models.ForeignKey(Users, on_delete=models.CASCADE)
    message = models.CharField(max_length=255)
    status = models.CharField(max_length=50, blank=True, null=True)
    created_at = models.CharField(max_length=255)
    
    class Meta:
        db_table = 'notifications'


class ActivityLogs(models.Model):
    log_id = models.BigAutoField(primary_key=True) 
    user = models.ForeignKey(Users, on_delete=models.CASCADE)
    action = models.CharField(max_length=255)
    log_type = models.CharField(max_length=50, blank=True, null=True)
    timestamp = models.CharField(max_length=255)
    ip_address = models.CharField(max_length=255, blank=True, null=True)
    
    class Meta:
        db_table = 'activity_logs'


class Invitations(models.Model):
    invite_id = models.BigAutoField(primary_key=True)
    organization = models.ForeignKey(Organizations, on_delete=models.CASCADE)
    invited_email = models.CharField(max_length=255)
    invited_by = models.ForeignKey(Users, on_delete=models.CASCADE)
    status = models.CharField(max_length=255)
    created_at = models.CharField(max_length=255)
    
    class Meta:
        db_table = 'invitations'


class Roles(models.Model):
    role_id = models.BigAutoField(primary_key=True)
    role_name = models.CharField(max_length=255)
    description = models.CharField(max_length=255, blank=True, null=True)
    
    class Meta:
        db_table = 'roles'


class Permissions(models.Model):
    permission_id = models.BigAutoField(primary_key=True)
    permission_name = models.CharField(max_length=255)
    description = models.CharField(max_length=255, blank=True, null=True)
    
    class Meta:
        db_table = 'permissions'


class RolePermissions(models.Model):
    role = models.ForeignKey(Roles, on_delete=models.CASCADE)
    permission = models.ForeignKey(Permissions, on_delete=models.CASCADE)
    
    class Meta:
        db_table = 'role_permissions'
        unique_together = ('role', 'permission')


class Reports(models.Model):
    report_id = models.IntegerField(primary_key=True)
    generated_by = models.ForeignKey(Users, on_delete=models.CASCADE)
    report_type = models.CharField(max_length=255, blank=True, null=True)
    description = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    status = models.CharField(max_length=255, blank=True, null=True)
    reviewed_by = models.ForeignKey(Users, on_delete=models.SET_NULL, null=True, blank=True, related_name='reviewed_reports')
    
    class Meta:
        db_table = 'reports'


class SupportTickets(models.Model):
    ticket_id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey(Users, on_delete=models.CASCADE)
    subject = models.CharField(max_length=255)
    message = models.TextField()
    status = models.CharField(max_length=50, blank=True, null=True)
    created_at = models.CharField(max_length=255)
    resolved_by = models.ForeignKey(Users, on_delete=models.SET_NULL, null=True, blank=True, related_name='resolved_tickets')
    
    class Meta:
        db_table = 'support_tickets'


class LoginSessions(models.Model):
    session_id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey(Users, on_delete=models.CASCADE)
    ip_address = models.CharField(max_length=255, blank=True, null=True)
    device_info = models.CharField(max_length=255, blank=True, null=True)
    login_time = models.CharField(max_length=255, blank=True, null=True)
    logout_time = models.CharField(max_length=255, blank=True, null=True)
    
    class Meta:
        db_table = 'login_sessions'


class TwoFactorAuth(models.Model):
    tfa_id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey(Users, on_delete=models.CASCADE)
    tfa_type = models.CharField(max_length=255, blank=True, null=True)
    secret_key = models.CharField(max_length=255, blank=True, null=True)
    is_enabled = models.BooleanField(default=False)
    created_at = models.CharField(max_length=255)
    
    class Meta:
        db_table = 'two_factor_auth'

class EmailOTPCodes(models.Model):
    otp_id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey(Users, on_delete=models.CASCADE)
    code_hash = models.CharField(max_length=128)
    purpose = models.CharField(max_length=32)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    max_attempts = models.PositiveSmallIntegerField(default=5)
    used = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "email_otp_codes"

    @property
    def is_expired(self):
        from django.utils import timezone
        return timezone.now() >= self.expires_at

class RememberTokens(models.Model):
    token_id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey(Users, on_delete=models.CASCADE)
    token_value = models.CharField(max_length=255)
    expires_at = models.CharField(max_length=255)
    
    class Meta:
        db_table = 'remember_tokens'


class PasswordResetRequests(models.Model):
    reset_id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey(Users, on_delete=models.CASCADE)
    reset_token = models.CharField(max_length=255)
    expires_at = models.CharField(max_length=255)
    used = models.BooleanField(default=False)
    
    class Meta:
        db_table = 'password_reset_requests'


class Settings(models.Model):
    setting_id = models.IntegerField(primary_key=True)
    user = models.ForeignKey(Users, on_delete=models.CASCADE)
    key = models.CharField(max_length=255)
    value = models.CharField(max_length=255)
    
    class Meta:
        db_table = 'settings'
        unique_together = ('user', 'key')