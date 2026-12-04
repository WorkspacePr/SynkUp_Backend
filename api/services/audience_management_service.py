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
    audience_ids = OrganizationUserRole.objects.filter(
        organization=organization, user=actor, role__name=TENANT_AUDIENCE_ADMIN,
        audience__isnull=False,
    ).values_list('audience_id', flat=True)
    return base.filter(Q(unit_id__in=unit_ids) | Q(audience_id__in=audience_ids))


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


def validate_unit_user_ids(*, organization, unit, user_ids, field_name='user_ids'):
    """Resolve active existing memberships without creating or inviting users."""
    unique_ids = list(dict.fromkeys(user_ids))
    memberships = list(OrganizationUsers.objects.filter(
        organization=organization,
        unit=unit,
        user_id__in=unique_ids,
        membership_status='active',
        access_status='active',
        is_active=True,
    ).select_related('user'))
    by_user_id = {membership.user_id: membership for membership in memberships}
    rejected = {
        str(user_id): 'User must be an active existing member of the selected unit.'
        for user_id in unique_ids
        if user_id not in by_user_id
    }
    if rejected:
        raise ValidationError({field_name: rejected})
    return [by_user_id[user_id] for user_id in unique_ids]


def classify_unit_user_ids(*, organization, unit, user_ids, actor=None):
    unique_ids = list(dict.fromkeys(user_ids))
    from api.services.user_management_service import visible_memberships
    candidates = visible_memberships(actor, organization) if actor else OrganizationUsers.objects.all()
    memberships = list(candidates.filter(
        organization=organization,
        unit=unit,
        user_id__in=unique_ids,
        membership_status='active',
        access_status='active',
        is_active=True,
    ).select_related('user'))
    by_user_id = {membership.user_id: membership for membership in memberships}
    rejected = [
        {
            'user_id': user_id,
            'reason': 'User must be an active existing member of the audience unit.',
        }
        for user_id in unique_ids
        if user_id not in by_user_id
    ]
    return [by_user_id[user_id] for user_id in unique_ids if user_id in by_user_id], rejected


def audience_admin_can_manage_members(actor, audience):
    assignment = OrganizationUserRole.objects.filter(
        organization=audience.organization,
        user=actor,
        audience=audience,
        role__name=TENANT_AUDIENCE_ADMIN,
    ).select_related('role').first()
    permissions = assignment.role.permissions if assignment and isinstance(assignment.role.permissions, dict) else {}
    return bool(permissions.get('manage_audience_members') or permissions.get('manage_members'))


def require_member_manage_scope(actor, audience):
    if user_has_organization_role(actor, audience.organization, {TENANT_SUPER_ADMIN}):
        return
    if user_has_organization_role(actor, audience.organization, {TENANT_UNIT_ADMIN}, unit=audience.unit):
        return
    if audience_admin_can_manage_members(actor, audience):
        return
    raise PermissionDenied('You do not have permission to manage members for this audience.')


@transaction.atomic
def assign_members_idempotently(*, audience, actor, user_ids):
    require_member_manage_scope(actor, audience)
    if audience.is_archived or not audience.is_active:
        raise ValidationError({'status': ['Members can only be assigned to active audiences.']})
    unique_ids = list(dict.fromkeys(user_ids))
    memberships, rejected = classify_unit_user_ids(
        organization=audience.organization,
        unit=audience.unit,
        actor=actor,
        user_ids=unique_ids,
    )
    active_ids = set(AudienceMember.objects.filter(
        audience=audience,
        user_id__in=unique_ids,
        is_active=True,
    ).values_list('user_id', flat=True))
    assigned = []
    for membership in memberships:
        if membership.user_id in active_ids:
            continue
        item, _ = AudienceMember.objects.get_or_create(
            audience=audience,
            user=membership.user,
        )
        if not item.is_active:
            item.is_active = True
            item.save(update_fields=['is_active'])
        assigned.append(membership.user_id)
    return {
        'assigned': assigned,
        'already_assigned': [user_id for user_id in unique_ids if user_id in active_ids],
        'rejected': rejected,
    }


@transaction.atomic
def assign_admins_idempotently(*, audience, actor, user_ids):
    require_manage_scope(actor, audience)
    if audience.is_archived or not audience.is_active:
        raise ValidationError({'status': ['Admins can only be assigned to active audiences.']})
    unique_ids = list(dict.fromkeys(user_ids))
    memberships, rejected = classify_unit_user_ids(
        organization=audience.organization,
        unit=audience.unit,
        user_ids=unique_ids,
    )
    role = OrganizationRole.objects.filter(
        organization=audience.organization,
        name=TENANT_AUDIENCE_ADMIN,
    ).first()
    if role is None:
        raise ValidationError({'admin_user_ids': ['Audience Admin role is not configured for this organization.']})
    existing = set(OrganizationUserRole.objects.filter(
        organization=audience.organization,
        audience=audience,
        role=role,
        user_id__in=unique_ids,
    ).values_list('user_id', flat=True))
    assigned = []
    for membership in memberships:
        if membership.user_id in existing:
            continue
        OrganizationUserRole.objects.create(
            organization=audience.organization,
            user=membership.user,
            role=role,
            unit=audience.unit,
            audience=audience,
        )
        assigned.append(membership.user_id)
    return {
        'assigned': assigned,
        'already_assigned': [user_id for user_id in unique_ids if user_id in existing],
        'rejected': rejected,
    }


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
