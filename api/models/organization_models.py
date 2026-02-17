"""
Organization Models
Models related to organizations, departments, and teams
"""
from django.db import models


class Organizations(models.Model):
    """Organization/Company model"""

    STATUS_CHOICES = [
        ('trial', 'Trial'),
        ('active', 'Active'),
        ('suspended', 'Suspended'),
        ('expired', 'Expired'),
        ('deleted', 'Deleted'),
    ]

    organization_id = models.BigAutoField(primary_key=True)
    name = models.CharField(max_length=255)
    slug = models.SlugField(unique=True)
    subdomain = models.CharField(max_length=255, unique=True)

    organization_type = models.CharField(max_length=50)
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default='trial')

    # email = models.CharField(max_length=255, blank=True, null=True)
    # phone = models.CharField(max_length=255, blank=True, null=True)
    # address = models.CharField(max_length=255, blank=True, null=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        db_table = 'organizations'


class Unit(models.Model):
    STATUS_CHOICES = [
        ('active', 'Active'),
        ('archived', 'Archived'),
    ]

    unit_id = models.BigAutoField(primary_key=True)

    organization = models.ForeignKey(
        'Organizations',
        on_delete=models.CASCADE,
        related_name='units'
    )

    name = models.CharField(max_length=255)

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='active'
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'organization_units'
        unique_together = ('organization', 'name')


class OrganizationUsers(models.Model):

    organization = models.ForeignKey(Organizations, on_delete=models.CASCADE)
    user = models.ForeignKey('Users', on_delete=models.CASCADE)

    unit = models.ForeignKey(
        Unit,
        on_delete=models.SET_NULL,
        null=True,
        blank=True
    )

    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = 'organization_users'
        unique_together = ('organization', 'user')


class OrganizationAudience(models.Model):
    AUDIENCE_TYPES = [
        ('class', 'Class'),
        ('department', 'Department'),
        ('service', 'Service'),
        ('team', 'Team'),
    ]

    audience_id = models.BigAutoField(primary_key=True)

    organization = models.ForeignKey(
        'Organizations',
        on_delete=models.CASCADE,
        related_name='audiences'
    )

    unit = models.ForeignKey(
        'Unit',
        on_delete=models.CASCADE,
        related_name='audiences'
    )

    name = models.CharField(max_length=255)
    audience_type = models.CharField(max_length=50, choices=AUDIENCE_TYPES)

    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'organization_audiences'
        unique_together = ('unit', 'name')


class AudienceMember(models.Model):
    audience = models.ForeignKey(
        OrganizationAudience,
        on_delete=models.CASCADE,
        related_name='members'
    )

    user = models.ForeignKey(
        'Users',
        on_delete=models.CASCADE
    )

    is_active = models.BooleanField(default=True)

    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'audience_members'
        unique_together = ('audience', 'user')


class OrganizationRole(models.Model):
    organization = models.ForeignKey(Organizations, on_delete=models.CASCADE)
    name = models.CharField(max_length=100)  # Super Admin, Unit Admin
    permissions = models.JSONField()  # {"create_unit": true, ...}

    class Meta:
        db_table = 'organization_roles'


class OrganizationUserRole(models.Model):
    organization = models.ForeignKey(Organizations, on_delete=models.CASCADE)
    user = models.ForeignKey('Users', on_delete=models.CASCADE)
    role = models.ForeignKey(OrganizationRole, on_delete=models.CASCADE)
    unit = models.ForeignKey(
        Unit, null=True, blank=True, on_delete=models.CASCADE)

    class Meta:
        db_table = 'organization_user_roles'


class OrganizationSubscription(models.Model):
    organization = models.OneToOneField(
        Organizations, on_delete=models.CASCADE)
    plan = models.CharField(max_length=50)
    status = models.CharField(max_length=20)
    trial_ends_at = models.DateTimeField(null=True, blank=True)
    next_billing_date = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'organization_subscriptions'


class OrganizationModules(models.Model):
    """Enabled modules for an organization"""

    organization = models.ForeignKey(Organizations, on_delete=models.CASCADE)
    module = models.ForeignKey('Modules', on_delete=models.CASCADE)
    is_enabled = models.BooleanField(default=True)
    config_json = models.JSONField(blank=True, null=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'organization_modules'
        unique_together = ('organization', 'module')


class OrganizationConfigurations(models.Model):
    """Organization-specific configuration settings"""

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
    """Link between organizations and reports"""

    organization = models.ForeignKey(Organizations, on_delete=models.CASCADE)
    report = models.ForeignKey('Reports', on_delete=models.CASCADE)

    class Meta:
        db_table = 'organization_reports'
        unique_together = ('organization', 'report')
