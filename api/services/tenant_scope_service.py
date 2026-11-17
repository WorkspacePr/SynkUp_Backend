"""Canonical tenant RBAC scope resolution from persisted memberships."""
from dataclasses import dataclass
from django.db.models import Q
from rest_framework.exceptions import PermissionDenied
from api.models import OrganizationAudience, OrganizationUserRole, OrganizationUsers, Unit

SUPER_ADMIN = "Super Admin"
UNIT_ADMIN = "Unit Admin"
AUDIENCE_ADMIN = "Audience Admin"

@dataclass(frozen=True)
class TenantScope:
    membership: OrganizationUsers
    roles: frozenset
    unit_ids: frozenset
    audience_ids: frozenset
    @property
    def organization(self): return self.membership.organization
    @property
    def is_super_admin(self): return SUPER_ADMIN in self.roles
    @property
    def is_unit_admin(self): return UNIT_ADMIN in self.roles
    @property
    def is_audience_admin(self): return AUDIENCE_ADMIN in self.roles

def resolve_tenant_scope(request):
    cached = getattr(request, "_resolved_tenant_rbac_scope", None)
    if cached is not None: return cached
    organization = getattr(request, "organization", None)
    current = getattr(request, "organization_membership", None)
    if not organization or not current or current.organization_id != organization.organization_id:
        raise PermissionDenied("An active membership in the resolved organization is required.")
    membership = OrganizationUsers.objects.select_related("organization").filter(
        pk=current.pk, user=request.user, organization=organization, is_active=True,
        membership_status="active", access_status="active",
    ).first()
    if not membership:
        raise PermissionDenied("An active membership in the resolved organization is required.")
    roles, units, audiences = set(), set(), set()
    assignments = OrganizationUserRole.objects.filter(organization=organization, user=request.user).select_related("role")
    for assignment in assignments:
        roles.add(assignment.role.name)
        if assignment.role.name == UNIT_ADMIN and assignment.unit_id: units.add(assignment.unit_id)
        if assignment.role.name == AUDIENCE_ADMIN and assignment.audience_id: audiences.add(assignment.audience_id)
    scope = TenantScope(membership, frozenset(roles), frozenset(units), frozenset(audiences))
    request._resolved_tenant_rbac_scope = scope
    return scope

def permitted_unit_ids(scope):
    if scope.is_super_admin:
        return Unit.objects.filter(organization=scope.organization).values_list("unit_id", flat=True)
    return scope.unit_ids

def permitted_audience_ids(scope):
    if scope.is_super_admin:
        return OrganizationAudience.objects.filter(organization=scope.organization).values_list("audience_id", flat=True)
    inherited = OrganizationAudience.objects.filter(organization=scope.organization, unit_id__in=scope.unit_ids).values_list("audience_id", flat=True)
    return set(inherited) | set(scope.audience_ids)

def unit_is_in_scope(scope, unit):
    return bool(unit and unit.organization_id == scope.organization.organization_id and (scope.is_super_admin or unit.unit_id in scope.unit_ids))

def audience_is_in_scope(scope, audience):
    return bool(audience and audience.organization_id == scope.organization.organization_id and (scope.is_super_admin or audience.unit_id in scope.unit_ids or audience.audience_id in scope.audience_ids))

def object_is_in_scope(scope, obj):
    if getattr(obj, "organization_id", None) != scope.organization.organization_id: return False
    if scope.is_super_admin: return True
    if scope.is_audience_admin and getattr(obj, "audience_id", None) in scope.audience_ids: return True
    return scope.is_unit_admin and getattr(obj, "unit_id", None) in scope.unit_ids

def scope_queryset(queryset, scope, *, organization_field="organization", unit_field="unit_id", audience_field="audience_id"):
    queryset = queryset.filter(**{organization_field: scope.organization})
    if scope.is_super_admin: return queryset
    condition = Q()
    if scope.unit_ids: condition |= Q(**{f"{unit_field}__in": scope.unit_ids})
    if scope.audience_ids: condition |= Q(**{f"{audience_field}__in": scope.audience_ids})
    return queryset.filter(condition) if condition else queryset.none()
