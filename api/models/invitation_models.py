"""
Invitation Models
Organization invitation system
"""
from django.db import models
from django.core.exceptions import ValidationError
from django.utils import timezone


class Invitations(models.Model):
    """Tracks invitations sent to potential organization members."""

    STATUS_PENDING = 'pending'
    STATUS_ACCEPTED = 'accepted'
    STATUS_DECLINED = 'declined'
    STATUS_EXPIRED = 'expired'
    STATUS_REVOKED = 'revoked'

    STATUS_CHOICES = [
        (STATUS_PENDING, 'Pending'),
        (STATUS_ACCEPTED, 'Accepted'),
        (STATUS_DECLINED, 'Declined'),
        (STATUS_EXPIRED, 'Expired'),
        (STATUS_REVOKED, 'Revoked'),
    ]

    PURPOSE_MEMBERSHIP = 'membership'
    PURPOSE_USER_ACCESS = 'user_access'
    PURPOSE_CHOICES = [
        (PURPOSE_MEMBERSHIP, 'Membership'),
        (PURPOSE_USER_ACCESS, 'Provisioned user access'),
    ]

    invite_id = models.BigAutoField(primary_key=True)
    organization = models.ForeignKey(
        'Organizations',
        on_delete=models.CASCADE,
        related_name='invitations'
    )
    invited_email = models.EmailField(max_length=255)
    purpose = models.CharField(
        max_length=32,
        choices=PURPOSE_CHOICES,
        default=PURPOSE_MEMBERSHIP,
    )
    provisioned_membership = models.ForeignKey(
        'OrganizationUsers',
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name='access_invitations',
    )
    invited_by = models.ForeignKey(
        'Users',
        on_delete=models.CASCADE,
        related_name='sent_invitations'
    )
    invited_role = models.ForeignKey(
        'OrganizationRole',
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name='invitations'
    )
    invited_unit = models.ForeignKey(
        'Unit',
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name='invitations'
    )
    invited_audience = models.ForeignKey(
        'OrganizationAudience',
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name='invitations'
    )
    token = models.CharField(max_length=255, unique=True, null=True, blank=True)
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=STATUS_PENDING
    )
    expires_at = models.DateTimeField(null=True, blank=True)
    accepted_at = models.DateTimeField(null=True, blank=True)
    declined_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.ForeignKey(
        'Users',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='revoked_invitations'
    )
    sent_at = models.DateTimeField(null=True, blank=True)
    delivery_status = models.CharField(max_length=32, blank=True, null=True)
    delivery_error = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'invitations'

    def clean(self):
        super().clean()

        if self.invited_role and self.invited_role.organization_id != self.organization_id:
            raise ValidationError({
                'invited_role': 'Invited role must belong to the same organization.'
            })

        if (
            self.provisioned_membership
            and self.provisioned_membership.organization_id != self.organization_id
        ):
            raise ValidationError({
                'provisioned_membership': 'Provisioned membership must belong to the same organization.'
            })

        if self.invited_unit and self.invited_unit.organization_id != self.organization_id:
            raise ValidationError({
                'invited_unit': 'Invited unit must belong to the same organization.'
            })

        if self.invited_audience and self.invited_audience.organization_id != self.organization_id:
            raise ValidationError({
                'invited_audience': 'Invited audience must belong to the same organization.'
            })

        if self.invited_audience and self.invited_unit and self.invited_audience.unit_id != self.invited_unit_id:
            raise ValidationError({
                'invited_audience': 'Invited audience must belong to the selected unit.'
            })

        if self.invited_role and self.invited_role.name == 'Super Admin':
            if self.invited_unit_id or self.invited_audience_id:
                raise ValidationError({
                    'invited_role': 'Super Admin invitations must be organization-wide.'
                })

        if self.status == self.STATUS_PENDING:
            if not self.invited_role_id:
                raise ValidationError({
                    'invited_role': 'Pending invitations must have an invited role.'
                })
            if not self.token:
                raise ValidationError({
                    'token': 'Pending invitations must have a secure token.'
                })
            if not self.expires_at:
                raise ValidationError({
                    'expires_at': 'Pending invitations must have an expiry timestamp.'
                })

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    @property
    def is_expired(self):
        return timezone.now() >= self.expires_at
