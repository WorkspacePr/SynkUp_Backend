import uuid

from django.db.models import Q, OuterRef, Subquery
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from api.models import (
    AudienceMember,
    Invitations,
    OrganizationAudience,
    OrganizationUserIdentifier,
    OrganizationUserRole,
    OrganizationUsers,
    Unit,
)
from api.permissions import (
    TENANT_AUDIENCE_ADMIN,
    TENANT_SUPER_ADMIN,
    TENANT_UNIT_ADMIN,
    get_user_organization_role_assignments,
    user_has_organization_role,
)


INTERNAL_EMAIL_DOMAIN = "members.invalid"
ADMIN_ROLES = {TENANT_SUPER_ADMIN, TENANT_UNIT_ADMIN, TENANT_AUDIENCE_ADMIN}


def role_api_value(value):
    normalized = (value or "Member").strip().lower().replace("-", "_").replace(" ", "_")
    return "user" if normalized in {"member", "student", "user"} else normalized


def role_filter_values(value):
    normalized = role_api_value(value)
    if normalized == "user":
        return {"Student", "Member"}
    return {role_model_value(value)}


def role_model_value(value):
    normalized = role_api_value(value)
    known = {
        "super_admin": TENANT_SUPER_ADMIN,
        "unit_admin": TENANT_UNIT_ADMIN,
        "audience_admin": TENANT_AUDIENCE_ADMIN,
        "user": "Member",
        "student": "Member",
        "member": "Member",
        "read_only_admin": "Read-Only Admin",
    }
    return known.get(normalized, (value or "Member").strip())


def build_internal_email(organization):
    return f"member-{organization.organization_id}-{uuid.uuid4().hex}@{INTERNAL_EMAIL_DOMAIN}"


def is_internal_email(value):
    return bool(value) and value.lower().endswith(f"@{INTERNAL_EMAIL_DOMAIN}")


def split_full_name(full_name):
    parts = (full_name or "").strip().split(None, 1)
    return (parts[0] if parts else "", parts[1] if len(parts) > 1 else "")


def get_actor_scope(user, organization):
    assignments = get_user_organization_role_assignments(user, organization)
    is_super_admin = user_has_organization_role(user, organization, {TENANT_SUPER_ADMIN})
    unit_ids = set(
        assignments.filter(role__name=TENANT_UNIT_ADMIN, unit__isnull=False)
        .values_list("unit_id", flat=True)
    )
    audience_ids = set(
        assignments.filter(role__name=TENANT_AUDIENCE_ADMIN, audience__isnull=False)
        .values_list("audience_id", flat=True)
    )
    return {
        "is_super_admin": is_super_admin,
        "unit_ids": unit_ids,
        "audience_ids": audience_ids,
    }


def visible_memberships(user, organization):
    latest = Invitations.objects.filter(provisioned_membership_id=OuterRef("pk")).order_by("-created_at", "-pk")
    queryset = OrganizationUsers.objects.filter(organization=organization).annotate(
        directory_invite_role=Subquery(latest.values("invited_role__name")[:1]),
        directory_invite_audience=Subquery(latest.values("invited_audience_id")[:1]),
    )
    scope = get_actor_scope(user, organization)
    if scope["is_super_admin"]:
        return queryset
    filters = Q()
    if scope["unit_ids"]:
        filters |= Q(unit_id__in=scope["unit_ids"])
    if scope["audience_ids"]:
        filters |= Q(
            user__audiencemember__audience_id__in=scope["audience_ids"],
            user__audiencemember__is_active=True,
        )
        filters |= Q(membership_status="pending", directory_invite_audience__in=scope["audience_ids"])
    if not filters:
        return queryset.none()
    return queryset.filter(filters).distinct()


def ensure_can_manage_membership(actor, organization, membership, *, admin_action=False):
    scope = get_actor_scope(actor, organization)
    if scope["is_super_admin"]:
        return
    if admin_action:
        raise PermissionDenied("Only Super Admin can manage tenant administrator roles or status.")
    if membership.unit_id in scope["unit_ids"]:
        return
    if AudienceMember.objects.filter(
        user=membership.user,
        audience_id__in=scope["audience_ids"],
        is_active=True,
    ).exists():
        return
    raise PermissionDenied("This user is outside your assigned tenant scope.")


def ensure_unit_in_scope(actor, organization, unit, audience_ids=None):
    scope = get_actor_scope(actor, organization)
    if scope["is_super_admin"]:
        return
    if unit.unit_id in scope["unit_ids"]:
        return
    requested = set(audience_ids or [])
    if requested and requested.issubset(scope["audience_ids"]):
        return
    raise PermissionDenied("The selected unit is outside your assigned tenant scope.")


def validate_unit_and_audiences(organization, unit_id, audience_ids):
    unit = Unit.objects.filter(
        organization=organization,
        unit_id=unit_id,
        is_archived=False,
    ).first()
    if not unit:
        raise ValidationError({"unit_id": ["Select a valid active tenant unit."]})
    audience_ids = list(dict.fromkeys(audience_ids or []))
    audiences = list(
        OrganizationAudience.objects.filter(
            organization=organization,
            unit=unit,
            audience_id__in=audience_ids,
            is_active=True,
            is_archived=False,
        )
    )
    if len(audiences) != len(audience_ids):
        raise ValidationError({"initial_audience_ids": ["Every audience must be active and belong to the selected unit."]})
    return unit, audiences


def membership_role_names(membership):
    prefetched = getattr(membership.user, "_prefetched_objects_cache", {}).get(
        "organization_role_assignments"
    )
    if prefetched is not None:
        return sorted({
            assignment.role.name
            for assignment in prefetched
            if assignment.organization_id == membership.organization_id
        })
    return list(
        OrganizationUserRole.objects.filter(
            organization=membership.organization,
            user=membership.user,
        ).order_by("role__name").values_list("role__name", flat=True).distinct()
    )


def primary_role(membership):
    if membership.membership_status == "pending":
        invitation = membership.access_invitations.select_related("invited_role").order_by("-created_at", "-pk").first()
        if invitation and invitation.invited_role:
            return invitation.invited_role.name
    roles = membership_role_names(membership)
    for role in (TENANT_SUPER_ADMIN, TENANT_UNIT_ADMIN, TENANT_AUDIENCE_ADMIN):
        if role in roles:
            return role
    return roles[0] if roles else "Member"


def membership_snapshot(membership):
    identifier = OrganizationUserIdentifier.objects.filter(
        organization=membership.organization,
        user=membership.user,
        is_active=True,
    ).order_by("-is_primary", "id").first()
    audience_ids = list(
        AudienceMember.objects.filter(
            user=membership.user,
            audience__organization=membership.organization,
            is_active=True,
        ).values_list("audience_id", flat=True)
    )
    return {
        "id": membership.user_id,
        "full_name": membership.display_name,
        "email": membership.contact_email,
        "matric_or_staff_id": identifier.identifier_value if identifier else None,
        "unit_id": membership.unit_id,
        "audience_ids": audience_ids,
        "role": role_api_value(primary_role(membership)),
        "status": "active" if membership.is_active and membership.membership_status == "active" else "inactive",
    }


def admin_assignments(membership):
    return OrganizationUserRole.objects.filter(
        organization=membership.organization,
        user=membership.user,
        role__name__in=ADMIN_ROLES,
    ).select_related("role", "unit", "audience")


def orphaned_admin_scopes(membership):
    orphaned = []
    assignments = admin_assignments(membership)
    for assignment in assignments:
        peers = OrganizationUserRole.objects.filter(
            organization=membership.organization,
            role=assignment.role,
            unit=assignment.unit,
            audience=assignment.audience,
        ).exclude(user=membership.user).filter(
            user__organization_memberships__organization=membership.organization,
            user__organization_memberships__is_active=True,
            user__organization_memberships__membership_status="active",
        )
        if not peers.exists():
            orphaned.append(assignment)
    return orphaned


def admin_scope_payload(assignments):
    scopes = []
    for assignment in assignments:
        if assignment.audience_id:
            scopes.append({
                "type": "audience",
                "id": assignment.audience_id,
                "name": assignment.audience.name,
            })
        elif assignment.unit_id:
            scopes.append({
                "type": "unit",
                "id": assignment.unit_id,
                "name": assignment.unit.name,
            })
        else:
            scopes.append({
                "type": "organization",
                "id": assignment.organization_id,
                "name": assignment.organization.name,
            })
    return scopes


def eligible_replacement_memberships(membership, assignments):
    candidates = OrganizationUsers.objects.filter(
        organization=membership.organization,
        is_active=True,
        membership_status="active",
    ).exclude(user=membership.user).select_related("user", "unit", "organization")
    for assignment in assignments:
        if assignment.unit_id:
            candidates = candidates.filter(unit_id=assignment.unit_id)
        if assignment.audience_id:
            candidates = candidates.filter(
                user__audiencemember__audience_id=assignment.audience_id,
                user__audiencemember__is_active=True,
            )
    return candidates.distinct()


def reassign_admin_scopes(membership, replacement):
    assignments = list(admin_assignments(membership))
    for assignment in assignments:
        if assignment.unit_id and replacement.unit_id != assignment.unit_id:
            raise ValidationError({
                "replacement_admin_id": [
                    f"Replacement admin must belong to unit '{assignment.unit.name}'."
                ]
            })
        if assignment.audience_id and not AudienceMember.objects.filter(
            user=replacement.user,
            audience=assignment.audience,
            is_active=True,
        ).exists():
            raise ValidationError({
                "replacement_admin_id": [
                    f"Replacement admin must be an active member of audience '{assignment.audience.name}'."
                ]
            })
    for assignment in assignments:
        OrganizationUserRole.objects.get_or_create(
            organization=assignment.organization,
            user=replacement.user,
            role=assignment.role,
            unit=assignment.unit,
            audience=assignment.audience,
        )
        assignment.delete()
    return assignments
