"""
Organization Models
Models related to organizations, units, audiences, roles,
subscriptions, modules, configurations, and reports.
"""

import os
import uuid

from django.db import models
from django.db.models import Q
from django.core.exceptions import ValidationError


def organization_logo_upload_to(instance, filename):
    _, extension = os.path.splitext(filename or "")
    normalized_extension = extension.lower() or ".bin"
    return f"organization_logos/{uuid.uuid4().hex}{normalized_extension}"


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
    logo = models.FileField(
        upload_to=organization_logo_upload_to,
        blank=True,
        null=True
    )
    timezone = models.CharField(max_length=100, blank=True, null=True)
    phone = models.CharField(max_length=50, blank=True, null=True)
    address = models.TextField(blank=True, null=True)

    # Current subscription / operational status
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='trial'
    )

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
        ('draft', 'Draft'),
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
    short_code = models.CharField(max_length=50, blank=True, null=True)
    type = models.CharField(max_length=100, blank=True, null=True)
    description = models.TextField(blank=True, null=True)
    location = models.TextField(blank=True, null=True)
    city = models.CharField(max_length=100, blank=True, null=True)
    state_region = models.CharField(max_length=100, blank=True, null=True)
    country = models.CharField(max_length=100, blank=True, null=True)
    is_active = models.BooleanField(default=True)
    is_archived = models.BooleanField(default=False)
    created_by = models.ForeignKey(
        'Users',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_units'
    )
    updated_by = models.ForeignKey(
        'Users',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='updated_units'
    )
    archived_by = models.ForeignKey(
        'Users',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='archived_units'
    )
    archived_at = models.DateTimeField(null=True, blank=True)
    archive_reason = models.TextField(blank=True, null=True)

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

    def clean(self):
        super().clean()

        normalized_name = (self.name or '').strip()
        if not normalized_name:
            raise ValidationError({'name': 'Unit name is required.'})
        self.name = normalized_name

        normalized_short_code = (self.short_code or '').strip().upper()
        self.short_code = normalized_short_code or None

        if self.organization_id and self.short_code:
            duplicate_code_qs = type(self).objects.filter(
                organization_id=self.organization_id,
                short_code__iexact=self.short_code,
            )
            if self.pk:
                duplicate_code_qs = duplicate_code_qs.exclude(pk=self.pk)
            if duplicate_code_qs.exists():
                raise ValidationError({'short_code': 'A unit with this short code already exists in the organization.'})

        if self.status not in {'draft', 'active', 'archived'}:
            raise ValidationError({'status': 'Invalid unit status.'})

        if self.is_archived or self.status == 'archived':
            self.status = 'archived'
            self.is_archived = True
            self.is_active = False
        elif self.status == 'active':
            self.status = 'active'
            self.is_archived = False
            self.is_active = True
        else:
            self.status = 'draft'
            self.is_archived = False
            self.is_active = False

        if self.created_by and not self.organization_id:
            raise ValidationError({
                'organization': 'Organization is required when assigning unit creators.'
            })

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)


# ============================================================
# ORGANIZATION USERS (Membership)
# ============================================================

class OrganizationUsers(models.Model):
    """
    Links users to organizations.
    Optionally assigns them to a specific unit.
    """

    MEMBERSHIP_STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('active', 'Active'),
        ('suspended', 'Suspended'),
        ('removed', 'Removed'),
    ]

    MEMBERSHIP_TYPE_CHOICES = [
        ('owner', 'Owner'),
        ('admin', 'Admin'),
        ('member', 'Member'),
    ]

    ACCESS_STATUS_CHOICES = [
        ('no_email', 'No email'),
        ('pending_invitation', 'Pending invitation'),
        ('pending_setup', 'Pending account setup'),
        ('active', 'Active'),
        ('invitation_expired', 'Invitation expired'),
        ('invitation_revoked', 'Invitation revoked'),
        ('disabled', 'Disabled'),
    ]

    organization = models.ForeignKey(
        Organizations,
        on_delete=models.CASCADE,
        related_name='memberships'
    )

    user = models.ForeignKey(
        'Users',
        on_delete=models.CASCADE,
        related_name='organization_memberships'
    )

    # Tenant-facing identity. Authentication still uses Users.email, while these
    # fields allow a person's display name and optional contact email to vary by
    # tenant without leaking changes into another organization membership.
    display_name = models.CharField(max_length=255, blank=True, null=True)
    contact_email = models.EmailField(blank=True, null=True)
    access_status = models.CharField(
        max_length=32,
        choices=ACCESS_STATUS_CHOICES,
        default='active',
    )

    # Optional unit assignment
    unit = models.ForeignKey(
        Unit,
        on_delete=models.SET_NULL,
        null=True,
        blank=True
    )

    is_active = models.BooleanField(default=True)
    membership_status = models.CharField(
        max_length=20,
        choices=MEMBERSHIP_STATUS_CHOICES,
        default='active'
    )
    membership_type = models.CharField(
        max_length=20,
        choices=MEMBERSHIP_TYPE_CHOICES,
        default='member'
    )
    is_primary_admin = models.BooleanField(default=False)
    joined_at = models.DateTimeField(null=True, blank=True)
    invited_at = models.DateTimeField(null=True, blank=True)
    accepted_at = models.DateTimeField(null=True, blank=True)
    invited_by = models.ForeignKey(
        'Users',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='organization_memberships_invited'
    )
    removed_by = models.ForeignKey(
        'Users',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='organization_memberships_removed'
    )
    removed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'organization_users'
        unique_together = ('organization', 'user')
        constraints = [
            models.UniqueConstraint(
                fields=['organization', 'contact_email'],
                condition=Q(contact_email__isnull=False),
                name='uniq_org_membership_contact_email',
            ),
        ]

    def clean(self):
        super().clean()

        self.display_name = (self.display_name or '').strip() or None
        self.contact_email = (self.contact_email or '').strip().lower() or None
        if self.organization_id and self.contact_email:
            duplicate_email = type(self).objects.filter(
                organization_id=self.organization_id,
                contact_email__iexact=self.contact_email,
            )
            if self.pk:
                duplicate_email = duplicate_email.exclude(pk=self.pk)
            if duplicate_email.exists():
                raise ValidationError({
                    'contact_email': 'Email already exists in this organization.'
                })

        if self.unit and self.unit.organization_id != self.organization_id:
            raise ValidationError({
                'unit': 'Selected unit must belong to the same organization.'
            })

        active_status = self.membership_status == 'active'
        if self.is_active != active_status:
            self.is_active = active_status

        if self.is_primary_admin and self.membership_status != 'active':
            raise ValidationError({
                'membership_status': 'Primary admin must be an active membership.'
            })

        if self.is_primary_admin and self.membership_type not in ('owner', 'admin'):
            raise ValidationError({
                'membership_type': 'Primary admin must be owner or admin.'
            })

        if (
            self.organization_id
            and self.pk
            and self._would_leave_org_without_primary_admin()
        ):
            raise ValidationError(
                'Every organization must keep at least one active primary admin.'
            )

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def _would_leave_org_without_primary_admin(self):
        current = type(self).objects.filter(
            organization_id=self.organization_id,
            is_primary_admin=True,
            membership_status='active'
        )

        if self.pk:
            current = current.exclude(pk=self.pk)

        losing_primary = (
            self.is_primary_admin is False or
            self.membership_status != 'active'
        )
        return losing_primary and not current.exists()


# ============================================================
# ORGANIZATION AUDIENCE
# ============================================================

class OrganizationAudience(models.Model):
    """
    Represents logical groupings inside a unit
    (e.g., Class, Department, Service, Team).
    """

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
    # Optional for legacy onboarding audiences; unique within a unit when set.
    identifier = models.CharField(max_length=100, blank=True, null=True)
    # Values are governed by the active ``audience_type`` reference-data
    # category rather than a second, model-local catalogue.
    audience_type = models.CharField(max_length=50)
    description = models.TextField(blank=True, null=True)
    expected_member_count = models.PositiveIntegerField(blank=True, null=True)
    metadata = models.JSONField(default=dict, blank=True)

    is_active = models.BooleanField(default=True)
    is_archived = models.BooleanField(default=False)

    # Audit timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'organization_audiences'
        unique_together = ('unit', 'name')
        constraints = [
            models.UniqueConstraint(
                fields=['unit', 'identifier'],
                condition=Q(identifier__isnull=False),
                name='uniq_audience_identifier_per_unit',
            ),
        ]

    def clean(self):
        super().clean()

        # Import locally to avoid coupling model import order to the reference
        # data service, which itself uses the model registry.
        from api.services.reference_data_service import validate_reference_code

        resolved_audience_type = validate_reference_code(
            'audience_type',
            self.audience_type,
            return_normalized=True,
            require_category=True,
        )
        if resolved_audience_type is None:
            raise ValidationError({
                'audience_type': 'Select a valid audience type.'
            })
        self.audience_type = resolved_audience_type

        if self.unit and self.unit.organization_id != self.organization_id:
            raise ValidationError({
                'unit': 'Unit must belong to the same organization.'
            })

        normalized_name = (self.name or '').strip()
        if not normalized_name:
            raise ValidationError({
                'name': 'Audience name is required.'
            })
        self.name = normalized_name

        self.identifier = (self.identifier or '').strip() or None

        if self.is_archived:
            self.is_active = False

    def get_audience_type_display(self):
        """Return the reference-data label while keeping legacy rows readable."""
        from api.models.reference_models import ReferenceItem

        label = ReferenceItem.objects.filter(
            category__code='audience_type',
            code=self.audience_type,
        ).values_list('label', flat=True).first()
        return label or (self.audience_type or '').replace('_', ' ').title()

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)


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


class OrganizationUserIdentifier(models.Model):
    """
    Organization-scoped user identifiers.
    Supports multiple identifiers per user while preserving a single primary.
    """

    organization = models.ForeignKey(
        Organizations,
        on_delete=models.CASCADE,
        related_name='user_identifiers'
    )

    user = models.ForeignKey(
        'Users',
        on_delete=models.CASCADE,
        related_name='organization_identifiers'
    )

    identifier_type = models.CharField(max_length=100)
    identifier_value = models.CharField(max_length=255)
    is_primary = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'organization_user_identifiers'
        constraints = [
            models.UniqueConstraint(
                fields=['organization', 'identifier_value'],
                condition=Q(is_active=True),
                name='uniq_active_org_identifier_value'
            ),
            models.UniqueConstraint(
                fields=['organization', 'user'],
                condition=Q(is_primary=True, is_active=True),
                name='uniq_active_primary_identifier_per_user'
            ),
        ]

    def clean(self):
        super().clean()

        if self.user_id and self.organization_id:
            membership_exists = OrganizationUsers.objects.filter(
                organization_id=self.organization_id,
                user_id=self.user_id,
            ).exists()
            if not membership_exists:
                raise ValidationError({
                    'user': 'User must belong to the same organization before assigning an identifier.'
                })

        normalized_type = (self.identifier_type or '').strip()
        if not normalized_type:
            raise ValidationError({'identifier_type': 'Identifier type is required.'})
        self.identifier_type = normalized_type

        normalized_value = (self.identifier_value or '').strip()
        if not normalized_value:
            raise ValidationError({'identifier_value': 'Identifier value is required.'})
        self.identifier_value = normalized_value

        if self.organization_id and self.is_active:
            duplicate_identifier = type(self).objects.filter(
                organization_id=self.organization_id,
                identifier_value__iexact=self.identifier_value,
                is_active=True,
            )
            if self.pk:
                duplicate_identifier = duplicate_identifier.exclude(pk=self.pk)
            if duplicate_identifier.exists():
                raise ValidationError({
                    'identifier_value': 'Identifier already exists in this organization.'
                })

        if self.is_primary and not self.is_active:
            raise ValidationError({'is_active': 'Primary identifiers must be active.'})

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)


class TenantUserImportBatch(models.Model):
    """Durable preview/confirm state for insert-only tenant user imports."""

    STATUS_CHOICES = [
        ('previewed', 'Previewed'),
        ('confirmed', 'Confirmed'),
        ('expired', 'Expired'),
    ]

    import_id = models.CharField(max_length=64, primary_key=True)
    organization = models.ForeignKey(
        Organizations,
        on_delete=models.CASCADE,
        related_name='user_import_batches',
    )
    created_by = models.ForeignKey(
        'Users',
        on_delete=models.SET_NULL,
        null=True,
        related_name='created_user_import_batches',
    )
    file_name = models.CharField(max_length=255)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='previewed')
    preview_rows = models.JSONField(default=list)
    valid_rows = models.JSONField(default=list)
    result = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    confirmed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'tenant_user_import_batches'
        ordering = ['-created_at']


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
        on_delete=models.CASCADE,
        related_name='roles'
    )

    name = models.CharField(max_length=100)

    # JSON-based permission structure
    # Example:
    # {
    #   "create_unit": true,
    #   "manage_users": true
    # }
    permissions = models.JSONField(blank=True, null=True)

    class Meta:
        db_table = 'organization_roles'
        unique_together = ('organization', 'name')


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
        on_delete=models.CASCADE,
        related_name='user_roles'
    )

    user = models.ForeignKey(
        'Users',
        on_delete=models.CASCADE,
        related_name='organization_role_assignments'
    )

    role = models.ForeignKey(
        OrganizationRole,
        on_delete=models.CASCADE,
        related_name='user_assignments'
    )

    unit = models.ForeignKey(
        Unit,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name='role_assignments'
    )

    audience = models.ForeignKey(
        'OrganizationAudience',
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name='role_assignments'
    )

    class Meta:
        db_table = 'organization_user_roles'

    def clean(self):
        super().clean()

        if self.role and self.role.organization_id != self.organization_id:
            raise ValidationError({
                'role': 'Role must belong to the same organization.'
            })

        if self.unit and self.unit.organization_id != self.organization_id:
            raise ValidationError({
                'unit': 'Unit must belong to the same organization.'
            })

        if self.audience and self.audience.organization_id != self.organization_id:
            raise ValidationError({
                'audience': 'Audience must belong to the same organization.'
            })

        if self.audience and self.unit and self.audience.unit_id != self.unit_id:
            raise ValidationError({
                'audience': 'Audience must belong to the selected unit.'
            })

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)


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

    STATUS_CHOICES = [
        ('active', 'Active'),
        ('past_due', 'Past due'),
        ('expired', 'Expired'),
        ('cancelled', 'Cancelled'),
        ('trial', 'Trial'),
    ]
    BILLING_CYCLE_CHOICES = [('monthly', 'Monthly'), ('annual', 'Annual')]

    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='trial')
    billing_cycle = models.CharField(max_length=20, choices=BILLING_CYCLE_CHOICES, default='monthly')
    current_period_ends_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    pending_plan = models.ForeignKey(
        'Plan', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='pending_subscriptions'
    )
    pending_billing_cycle = models.CharField(
        max_length=20, choices=BILLING_CYCLE_CHOICES, null=True, blank=True
    )

    trial_ends_at = models.DateTimeField(null=True, blank=True)
    next_billing_date = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True, null=True)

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


class OrganizationRolePermission(models.Model):
    """Relational tenant permission grants for organization roles."""

    role = models.ForeignKey(
        'OrganizationRole',
        on_delete=models.CASCADE,
        related_name='role_permissions'
    )
    permission = models.ForeignKey(
        'OrganizationPermission',
        on_delete=models.CASCADE,
        related_name='permission_roles'
    )

    class Meta:
        db_table = 'organization_role_permissions'
        unique_together = ('role', 'permission')
