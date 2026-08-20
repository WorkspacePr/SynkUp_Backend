"""Tenant-scoped query and mutation primitives for the Audience dashboards."""
from django.db import transaction
from django.db.models import Count, Q
from rest_framework.exceptions import PermissionDenied, ValidationError

from api.models import (AudienceMember, Invitations, OrganizationAudience,
                        OrganizationRole, OrganizationUserRole, OrganizationUsers)
from api.permissions import TENANT_AUDIENCE_ADMIN, TENANT_SUPER_ADMIN, TENANT_UNIT_ADMIN, user_has_organization_role


def audience_status(audience):
    return 'archived' if audience.is_archived else ('active' if audience.is_active else 'inactive')


def visible_audiences(actor, organization):
    base = OrganizationAudience.objects.filter(organization=organization)
    if user_has_organization_role(actor, organization, {TENANT_SUPER_ADMIN}):
        return base
    unit_ids = OrganizationUserRole.objects.filter(
        organization=organization, user=actor, role__name=TENANT_UNIT_ADMIN,
        unit__isnull=False,
    ).values_list('unit_id', flat=True)
    return base.filter(unit_id__in=unit_ids)


def require_manage_scope(actor, audience):
    if user_has_organization_role(actor, audience.organization, {TENANT_SUPER_ADMIN}):
        return
    if not user_has_organization_role(actor, audience.organization, {TENANT_UNIT_ADMIN}, unit=audience.unit):
        raise PermissionDenied('Audience mutations are limited to your assigned unit.')


def annotate_audiences(queryset):
    return queryset.select_related('unit').annotate(
        member_count=Count('members', filter=Q(members__is_active=True), distinct=True),
        pending_count=Count('invitations', filter=Q(invitations__status='pending'), distinct=True),
        admin_count=Count('role_assignments', filter=Q(role_assignments__role__name=TENANT_AUDIENCE_ADMIN), distinct=True),
    )


def eligible_memberships(audience, user_ids):
    rows = OrganizationUsers.objects.filter(
        organization=audience.organization, unit=audience.unit, user_id__in=user_ids,
        membership_status='active', is_active=True,
    ).select_related('user')
    if rows.count() != len(set(user_ids)):
        raise ValidationError({'user_ids': ['Each user must be an active member of this audience unit.']})
    return list(rows)


@transaction.atomic
def set_audience_admins(*, audience, actor, user_ids, replace=False):
    require_manage_scope(actor, audience)
    if audience.is_archived:
        raise ValidationError({'status': ['Archived audiences must be reactivated before changing admins.']})
    memberships = eligible_memberships(audience, user_ids)
    role = OrganizationRole.objects.filter(organization=audience.organization, name=TENANT_AUDIENCE_ADMIN).first()
    if not role:
        raise ValidationError({'assigned_admin_ids': ['Audience Admin role is not configured for this organization.']})
    if replace:
        OrganizationUserRole.objects.filter(organization=audience.organization, audience=audience, role=role).exclude(user_id__in=user_ids).delete()
    existing = set(OrganizationUserRole.objects.filter(organization=audience.organization, audience=audience, role=role).values_list('user_id', flat=True))
    duplicates = existing.intersection(user_ids)
    if duplicates and not replace:
        raise ValidationError({'user_ids': ['One or more users are already Audience Admins.']})
    for membership in memberships:
        OrganizationUserRole.objects.get_or_create(organization=audience.organization, user=membership.user, role=role, unit=audience.unit, audience=audience)


@transaction.atomic
def add_members(*, audience, actor, user_ids):
    require_manage_scope(actor, audience)
    if audience.is_archived or not audience.is_active:
        raise ValidationError({'status': ['Members can only be added to active audiences.']})
    memberships = eligible_memberships(audience, user_ids)
    existing = set(AudienceMember.objects.filter(audience=audience, user_id__in=user_ids, is_active=True).values_list('user_id', flat=True))
    if existing:
        raise ValidationError({'user_ids': ['One or more users are already active audience members.']})
    for membership in memberships:
        item, _ = AudienceMember.objects.get_or_create(audience=audience, user=membership.user)
        if not item.is_active:
            item.is_active = True
            item.save(update_fields=['is_active'])
