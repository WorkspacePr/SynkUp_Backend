"""
Organization Models
Models related to organizations, units, audiences, roles,
subscriptions, modules, configurations, and reports.
"""

from django.db import models


# ============================================================
# ORGANIZATION
# ============================================================

class Organizations(models.Model):
    """
    Organization / Company model.
    Represents a tenant in the multi-tenant system.
    """

    # Possible lifecycle states of an organization
    STATUS_CHOICES = [
        ('trial', 'Trial'),
        ('active', 'Active'),
        ('suspended', 'Suspended'),
        ('expired', 'Expired'),
        ('deleted', 'Deleted'),
    ]

    organization_id = models.BigAutoField(primary_key=True)

    # Basic organization identity fields
    name = models.CharField(max_length=255)
    slug = models.SlugField(unique=True)
    subdomain = models.CharField(max_length=255, unique=True)
    official_email = models.EmailField(blank=True, null=True)

    organization_type = models.CharField(max_length=50)
    industry_sector = models.CharField(max_length=100, blank=True, null=True)
    country = models.CharField(max_length=100, blank=True, null=True)
    city = models.CharField(max_length=100, blank=True, null=True)

    # Current subscription / operational status
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='trial'
    )

    # Optional contact information (commented out for future use)
    # email = models.CharField(max_length=255, blank=True, null=True)
    # phone = models.CharField(max_length=255, blank=True, null=True)
    # address = models.CharField(max_length=255, blank=True, null=True)

    # Audit timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'organizations'


# ============================================================
# UNIT (Department / Branch / Division)
# ============================================================

class Unit(models.Model):
    """
    Represents a structural subdivision of an organization
    (e.g., Department, Campus, Branch).
    """

    STATUS_CHOICES = [
        ('active', 'Active'),
        ('archived', 'Archived'),
    ]

    unit_id = models.BigAutoField(primary_key=True)

    # Each unit belongs to one organization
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

    # Audit timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'organization_units'
        unique_together = ('organization', 'name')


# ============================================================
# ORGANIZATION USERS (Membership)
# ============================================================

class OrganizationUsers(models.Model):
    """
    Links users to organizations.
    Optionally assigns them to a specific unit.
    """

    organization = models.ForeignKey(
        Organizations,
        on_delete=models.CASCADE
    )

    user = models.ForeignKey(
        'Users',
        on_delete=models.CASCADE
    )

    # Optional unit assignment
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


# ============================================================
# ORGANIZATION AUDIENCE
# ============================================================

class OrganizationAudience(models.Model):
    """
    Represents logical groupings inside a unit
    (e.g., Class, Department, Service, Team).
    """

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

    # Audit timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'organization_audiences'
        unique_together = ('unit', 'name')


# ============================================================
# AUDIENCE MEMBERS
# ============================================================

class AudienceMember(models.Model):
    """
    Links users to a specific audience group.
    """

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


# ============================================================
# ORGANIZATION ROLES
# ============================================================

class OrganizationRole(models.Model):
    """
    Defines roles within an organization
    (e.g., Super Admin, Unit Admin).
    """

    organization = models.ForeignKey(
        Organizations,
        on_delete=models.CASCADE
    )

    name = models.CharField(max_length=100)

    # JSON-based permission structure
    # Example:
    # {
    #   "create_unit": true,
    #   "manage_users": true
    # }
    permissions = models.JSONField()

    class Meta:
        db_table = 'organization_roles'


# ============================================================
# ORGANIZATION USER ROLES
# ============================================================

class OrganizationUserRole(models.Model):
    """
    Assigns a role to a user within an organization.
    Role may optionally be scoped to a specific unit.
    """

    organization = models.ForeignKey(
        Organizations,
        on_delete=models.CASCADE
    )

    user = models.ForeignKey(
        'Users',
        on_delete=models.CASCADE
    )

    role = models.ForeignKey(
        OrganizationRole,
        on_delete=models.CASCADE
    )

    unit = models.ForeignKey(
        Unit,
        null=True,
        blank=True,
        on_delete=models.CASCADE
    )

    class Meta:
        db_table = 'organization_user_roles'


# ============================================================
# ORGANIZATION SUBSCRIPTION
# ============================================================

class OrganizationSubscription(models.Model):
    """
    Stores subscription details for an organization.
    One-to-one relationship with Organizations.
    """

    organization = models.OneToOneField(
        Organizations,
        on_delete=models.CASCADE
    )

    plan = models.ForeignKey(
        'Plan',
        on_delete=models.CASCADE,
        null=True,
        related_name='subscriptions'
    )

    status = models.CharField(max_length=20)

    trial_ends_at = models.DateTimeField(null=True, blank=True)
    next_billing_date = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'organization_subscriptions'


# ============================================================
# ORGANIZATION MODULES
# ============================================================

class OrganizationModules(models.Model):
    """
    Stores which system modules are enabled
    for a specific organization.
    """

    organization = models.ForeignKey(
        Organizations,
        on_delete=models.CASCADE
    )

    module = models.ForeignKey(
        'Modules',
        on_delete=models.CASCADE
    )

    is_enabled = models.BooleanField(default=True)

    # Optional configuration per module
    config_json = models.JSONField(blank=True, null=True)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'organization_modules'
        unique_together = ('organization', 'module')


# ============================================================
# ORGANIZATION CONFIGURATIONS
# ============================================================

class OrganizationConfigurations(models.Model):
    """
    Stores key-value configuration settings
    specific to an organization.
    """

    config_id = models.IntegerField(primary_key=True)

    organization = models.ForeignKey(
        Organizations,
        on_delete=models.CASCADE
    )

    key = models.CharField(max_length=255)
    value = models.TextField()

    description = models.TextField(blank=True, null=True)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'organization_configurations'
        unique_together = ('organization', 'key')


# ============================================================
# ORGANIZATION REPORTS
# ============================================================

class OrganizationReports(models.Model):
    """
    Links organizations to available reports.
    """

    organization = models.ForeignKey(
        Organizations,
        on_delete=models.CASCADE
    )

    report = models.ForeignKey(
        'Reports',
        on_delete=models.CASCADE
    )

    class Meta:
        db_table = 'organization_reports'
        unique_together = ('organization', 'report')
