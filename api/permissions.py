from rest_framework import permissions
from rest_framework.permissions import BasePermission

from .models import (
    Invitations,
    AudienceMember,
    OrganizationAudience,
    OrganizationUserRole,
    OrganizationUsers,
    PlatformRolePermission,
    PlatformUserRole,
    Unit,
)


PLATFORM_SYSTEM_ADMIN = "System Admin"
PLATFORM_BILLING_ROLES = {PLATFORM_SYSTEM_ADMIN, "Operations"}
PLATFORM_AUDIT_VIEW_PERMISSION = "view_platform_audit_logs"
TENANT_SUPER_ADMIN = "Super Admin"
TENANT_UNIT_ADMIN = "Unit Admin"
TENANT_AUDIENCE_ADMIN = "Audience Admin"
TENANT_READ_ONLY_ADMIN = "Read-Only Admin"
TENANT_MEMBER = "Member"
TENANT_ADMIN_ROLES = {
    TENANT_SUPER_ADMIN,
    TENANT_UNIT_ADMIN,
    TENANT_AUDIENCE_ADMIN,
    TENANT_READ_ONLY_ADMIN,
}
ACTIVE_MEMBERSHIP_STATUS = "active"
TENANT_ROLE_RANK = {
    TENANT_MEMBER: 10,
    TENANT_READ_ONLY_ADMIN: 20,
    TENANT_AUDIENCE_ADMIN: 30,
    TENANT_UNIT_ADMIN: 40,
    TENANT_SUPER_ADMIN: 50,
}


def get_user_platform_roles(user):
    if not user or not user.is_authenticated:
        return set()

    return set(
        PlatformUserRole.objects.filter(user=user)
        .select_related("role")
        .values_list("role__name", flat=True)
    )


def user_has_platform_role(user, role_names=None):
    if not user or not user.is_authenticated:
        return False

    if getattr(user, "is_superuser", False):
        return True

    role_names = set(role_names or [])
    assigned_roles = get_user_platform_roles(user)
    return bool(assigned_roles & role_names) if role_names else bool(assigned_roles)


def user_has_platform_permission(user, permission_code):
    if not user or not user.is_authenticated:
        return False

    if getattr(user, "is_superuser", False):
        return True

    return PlatformRolePermission.objects.filter(
        role__user_assignments__user=user,
        permission__code=permission_code
    ).exists()


def get_active_membership(user, organization=None):
    if not user or not user.is_authenticated:
        return None

    queryset = OrganizationUsers.objects.filter(
        user=user,
        membership_status=ACTIVE_MEMBERSHIP_STATUS,
        is_active=True,
        access_status="active",
    ).select_related("organization", "unit")

    if organization is not None:
        org_id = getattr(organization, "organization_id", organization)
        queryset = queryset.filter(organization_id=org_id)
        return queryset.first()

    memberships = list(queryset[:2])
    if len(memberships) == 1:
        return memberships[0]
    return None


def ensure_active_membership(user, organization=None):
    return get_active_membership(user, organization=organization) is not None


def _role_scope_matches(assignment, unit=None, audience=None):
    if assignment.audience_id is not None:
        return audience is not None and assignment.audience_id == getattr(audience, "audience_id", audience)

    if assignment.unit_id is not None:
        if audience is not None and getattr(audience, "unit_id", None) == assignment.unit_id:
            return True
        return unit is not None and assignment.unit_id == getattr(unit, "unit_id", unit)

    return True


def user_has_organization_role(user, organization, role_names=None, unit=None, audience=None):
    if not user or not user.is_authenticated:
        return False

    membership = get_active_membership(user, organization=organization)
    if not membership:
        return False

    role_names = set(role_names or [])
    assignments = OrganizationUserRole.objects.filter(
        user=user,
        organization_id=getattr(organization, "organization_id", organization),
    ).select_related("role", "unit", "audience")

    for assignment in assignments:
        if role_names and assignment.role.name not in role_names:
            continue
        if _role_scope_matches(assignment, unit=unit, audience=audience):
            return True

    return False


def is_tenant_admin_membership(user, organization=None, membership=None):
    """Return whether an active tenant membership has an administrator role."""
    membership = membership or get_active_membership(user, organization=organization)
    if not membership:
        return False
    return OrganizationUserRole.objects.filter(
        user=user,
        organization_id=membership.organization_id,
        role__name__in=TENANT_ADMIN_ROLES,
    ).exists()


def get_user_organization_role_assignments(user, organization):
    if not user or not user.is_authenticated:
        return OrganizationUserRole.objects.none()

    membership = get_active_membership(user, organization=organization)
    if not membership:
        return OrganizationUserRole.objects.none()

    return OrganizationUserRole.objects.filter(
        user=user,
        organization_id=getattr(organization, "organization_id", organization),
    ).select_related("role", "unit", "audience")


def get_highest_organization_role_rank(user, organization, unit=None, audience=None):
    highest = 0
    for assignment in get_user_organization_role_assignments(user, organization):
        if not _role_scope_matches(assignment, unit=unit, audience=audience):
            continue
        highest = max(highest, TENANT_ROLE_RANK.get(assignment.role.name, 0))
    return highest


def can_assign_organization_role(user, organization, role_name, unit=None, audience=None):
    target_rank = TENANT_ROLE_RANK.get(role_name, 0)
    if target_rank == 0:
        return False
    inviter_rank = get_highest_organization_role_rank(
        user,
        organization,
        unit=unit,
        audience=audience
    )
    return inviter_rank >= target_rank and inviter_rank > 0


def user_can_manage_billing(user, organization):
    return (bool(getattr(user, 'is_active', False))
            and getattr(organization, 'status', None) not in {'suspended', 'deleted'}
            and user_has_organization_role(user, organization, {TENANT_SUPER_ADMIN})
            and OrganizationUsers.objects.filter(
                user=user, organization=organization, is_primary_admin=True,
                is_active=True, membership_status='active', access_status='active',
            ).exists())


def user_can_manage_org_members(user, organization):
    return user_has_organization_role(user, organization, {TENANT_SUPER_ADMIN})


def user_can_manage_org_modules(user, organization):
    return user_has_organization_role(user, organization, {TENANT_SUPER_ADMIN})


def user_can_manage_unit(user, organization, unit=None):
    return (
        user_has_organization_role(user, organization, {TENANT_SUPER_ADMIN}) or
        (unit is not None and user_has_organization_role(
            user,
            organization,
            {TENANT_UNIT_ADMIN},
            unit=unit,
        ))
    )


def user_can_manage_audience(user, organization, unit=None, audience=None):
    return (
        user_has_organization_role(user, organization, {TENANT_SUPER_ADMIN}) or
        (unit is not None and user_has_organization_role(
            user,
            organization,
            {TENANT_UNIT_ADMIN},
            unit=unit,
        )) or
        (audience is not None and user_has_organization_role(
            user,
            organization,
            {TENANT_AUDIENCE_ADMIN},
            unit=unit,
            audience=audience,
        ))
    )


def user_can_update_onboarding(user, organization):
    membership = get_active_membership(user, organization=organization)
    if not membership:
        return False
    if membership.is_primary_admin:
        return True
    return user_has_organization_role(user, organization, {TENANT_SUPER_ADMIN})


def get_onboarding_viewable_units(user, organization):
    if not user or not user.is_authenticated:
        return Unit.objects.none()

    base_queryset = Unit.objects.filter(
        organization=organization,
        is_archived=False,
    ).distinct()

    if user_has_platform_role(user, {PLATFORM_SYSTEM_ADMIN}):
        return base_queryset

    membership = get_active_membership(user, organization=organization)
    if not membership:
        return Unit.objects.none()

    if membership.is_primary_admin or user_has_organization_role(
        user,
        organization,
        {TENANT_SUPER_ADMIN},
    ):
        return base_queryset

    role_assignments = get_user_organization_role_assignments(user, organization)
    visible_unit_ids = set()

    visible_unit_ids.update(
        role_assignments.filter(
            role__name=TENANT_UNIT_ADMIN,
            unit__isnull=False,
        ).values_list("unit_id", flat=True)
    )

    audience_ids = list(
        role_assignments.filter(
            role__name=TENANT_AUDIENCE_ADMIN,
            audience__isnull=False,
        ).values_list("audience_id", flat=True)
    )
    if audience_ids:
        visible_unit_ids.update(
            OrganizationAudience.objects.filter(
                organization=organization,
                audience_id__in=audience_ids,
            ).values_list("unit_id", flat=True)
        )

    if membership.unit_id:
        visible_unit_ids.add(membership.unit_id)

    if not visible_unit_ids:
        return Unit.objects.none()

    return base_queryset.filter(unit_id__in=visible_unit_ids)


def get_onboarding_viewable_admin_invites(user, organization):
    if not user or not user.is_authenticated:
        return Invitations.objects.none()

    base_queryset = Invitations.objects.filter(
        organization=organization,
    ).select_related(
        "organization",
        "invited_by",
        "invited_role",
        "invited_unit",
        "invited_audience",
        "revoked_by",
    )

    if user_has_platform_role(user, {PLATFORM_SYSTEM_ADMIN}):
        return base_queryset

    membership = get_active_membership(user, organization=organization)
    if not membership:
        return Invitations.objects.none()

    if membership.is_primary_admin or user_has_organization_role(
        user,
        organization,
        {TENANT_SUPER_ADMIN},
    ):
        return base_queryset

    role_assignments = get_user_organization_role_assignments(user, organization)
    visible_filters = []

    unit_ids = list(
        role_assignments.filter(
            role__name=TENANT_UNIT_ADMIN,
            unit__isnull=False,
        ).values_list("unit_id", flat=True)
    )
    if unit_ids:
        visible_filters.append({"invited_unit_id__in": unit_ids})

    audience_ids = list(
        role_assignments.filter(
            role__name=TENANT_AUDIENCE_ADMIN,
            audience__isnull=False,
        ).values_list("audience_id", flat=True)
    )
    if audience_ids:
        visible_filters.append({"invited_audience_id__in": audience_ids})

    if not visible_filters:
        return Invitations.objects.none()

    queryset = Invitations.objects.none()
    for scoped_filter in visible_filters:
        queryset = queryset | base_queryset.filter(**scoped_filter)
    return queryset.distinct()


def get_onboarding_viewable_audiences(user, organization):
    if not user or not user.is_authenticated:
        return OrganizationAudience.objects.none()

    base_queryset = OrganizationAudience.objects.filter(
        organization=organization,
        is_archived=False,
        is_active=True,
    ).select_related("unit").distinct()

    if user_has_platform_role(user, {PLATFORM_SYSTEM_ADMIN}):
        return base_queryset

    membership = get_active_membership(user, organization=organization)
    if not membership:
        return OrganizationAudience.objects.none()

    if membership.is_primary_admin or user_has_organization_role(
        user,
        organization,
        {TENANT_SUPER_ADMIN},
    ):
        return base_queryset

    role_assignments = get_user_organization_role_assignments(user, organization)
    visible_audience_ids = set(
        role_assignments.filter(
            role__name=TENANT_AUDIENCE_ADMIN,
            audience__isnull=False,
        ).values_list("audience_id", flat=True)
    )
    visible_unit_ids = set(
        role_assignments.filter(
            role__name=TENANT_UNIT_ADMIN,
            unit__isnull=False,
        ).values_list("unit_id", flat=True)
    )

    member_audience_ids = set(
        AudienceMember.objects.filter(
            user=user,
            is_active=True,
            audience__organization=organization,
        ).values_list("audience_id", flat=True)
    )
    visible_audience_ids.update(member_audience_ids)

    queryset = OrganizationAudience.objects.none()
    if visible_unit_ids:
        queryset = queryset | base_queryset.filter(unit_id__in=visible_unit_ids)
    if visible_audience_ids:
        queryset = queryset | base_queryset.filter(audience_id__in=visible_audience_ids)
    return queryset.distinct()


def user_can_manage_onboarding_audience(user, organization, unit=None, audience=None):
    membership = get_active_membership(user, organization=organization)
    if not membership:
        return False
    if membership.is_primary_admin:
        return True
    if user_has_organization_role(user, organization, {TENANT_SUPER_ADMIN}):
        return True
    if unit is not None and user_has_organization_role(
        user,
        organization,
        {TENANT_UNIT_ADMIN},
        unit=unit,
    ):
        return True
    return False


class IsPlatformAdmin(BasePermission):
    def has_permission(self, request, view):
        return user_has_platform_role(request.user, {PLATFORM_SYSTEM_ADMIN})


class IsSystemAdmin(IsPlatformAdmin):
    pass


class IsPlatformBillingAdmin(BasePermission):
    def has_permission(self, request, view):
        return user_has_platform_role(request.user, PLATFORM_BILLING_ROLES)


class CanViewPlatformAuditLogs(BasePermission):
    def has_permission(self, request, view):
        if user_has_platform_role(request.user, {PLATFORM_SYSTEM_ADMIN}):
            return True
        return (
            user_has_platform_role(request.user) and
            user_has_platform_permission(request.user, PLATFORM_AUDIT_VIEW_PERMISSION)
        )


class IsActiveOrganizationMember(permissions.BasePermission):
    def has_permission(self, request, view):
        return getattr(request, "organization_membership", None) is not None

    def has_object_permission(self, request, view, obj):
        if hasattr(obj, 'organization'):
            return ensure_active_membership(request.user, obj.organization)
        if hasattr(obj, 'organization_id'):
            return ensure_active_membership(request.user, obj.organization_id)
        return False

class IsActiveTenantMember(BasePermission):
    def has_permission(self, request, view):
        from api.services.tenant_context_service import require_tenant_context
        from api.services.tenant_scope_service import resolve_tenant_scope
        require_tenant_context(request)
        resolve_tenant_scope(request)
        return True

class _TenantRolesPermission(IsActiveTenantMember):
    allowed_roles = frozenset()
    def has_permission(self, request, view):
        super().has_permission(request, view)
        from api.services.tenant_scope_service import resolve_tenant_scope
        return bool(resolve_tenant_scope(request).roles & self.allowed_roles)
    def has_object_permission(self, request, view, obj):
        from api.services.tenant_scope_service import object_is_in_scope, resolve_tenant_scope
        return object_is_in_scope(resolve_tenant_scope(request), obj)

class IsTenantSuperAdmin(_TenantRolesPermission):
    allowed_roles = frozenset({TENANT_SUPER_ADMIN})

class IsTenantSuperOrUnitAdmin(_TenantRolesPermission):
    allowed_roles = frozenset({TENANT_SUPER_ADMIN, TENANT_UNIT_ADMIN})

class CanAccessDashboard(_TenantRolesPermission):
    allowed_roles = frozenset({TENANT_SUPER_ADMIN, TENANT_UNIT_ADMIN, TENANT_AUDIENCE_ADMIN})

class CanReadScopedUsers(CanAccessDashboard):
    def has_permission(self, request, view):
        from api.services.tenant_scope_service import resolve_tenant_scope
        if not super().has_permission(request, view):
            return False
        scope = resolve_tenant_scope(request)
        return bool(scope.is_super_admin or scope.unit_ids or scope.audience_ids)

    def has_object_permission(self, request, view, obj):
        return view.get_queryset().filter(pk=obj.pk).exists()


class CanAccessSession(CanAccessDashboard): pass
class CanAccessAttendance(CanAccessDashboard): pass
class CanAccessReport(CanAccessDashboard): pass

class HasUnitScope(BasePermission):
    def has_object_permission(self, request, view, obj):
        from api.services.tenant_scope_service import resolve_tenant_scope, unit_is_in_scope
        unit = obj if isinstance(obj, Unit) else getattr(obj, "unit", None)
        return unit_is_in_scope(resolve_tenant_scope(request), unit)

class HasAudienceScope(BasePermission):
    def has_object_permission(self, request, view, obj):
        from api.services.tenant_scope_service import audience_is_in_scope, resolve_tenant_scope
        audience = obj if isinstance(obj, OrganizationAudience) else getattr(obj, "audience", None)
        return audience_is_in_scope(resolve_tenant_scope(request), audience)


class IsActiveMobileTenantUser(BasePermission):
    """Requires an active tenant-scoped token for the mobile app surface."""

    def has_permission(self, request, view):
        from rest_framework.exceptions import AuthenticationFailed, PermissionDenied, NotAuthenticated
        from rest_framework_simplejwt.utils import get_md5_hash_password
        if not request.user or not request.user.is_authenticated:
            raise NotAuthenticated()
        token = getattr(request, "auth", None)
        organization_id = token.get("organization_id") if token else None
        if not organization_id:
            raise PermissionDenied('An organisation-bound token is required.')
        membership = get_active_membership(request.user, organization=organization_id)
        if not membership:
            raise PermissionDenied('Active membership is required.')
        if membership.organization.status not in {'active', 'trial'}:
            raise PermissionDenied('Organisation access is restricted.')
        changed = request.user.password_changed_at
        if (token.get('member_password_hash') and token['member_password_hash'] != get_md5_hash_password(request.user.password)) or (changed and token.get('iat', 0) < int(changed.timestamp())):
            raise AuthenticationFailed('This token is no longer valid.', code='token_revoked')
        request.member_membership = membership
        return True


class TenantSuperAdminPermission(BasePermission):
    def has_permission(self, request, view):
        organization = getattr(request, "organization", None)
        if organization is None:
            organization_id = (
                request.data.get("organization_id")
                or request.query_params.get("organization_id")
            )
            if not organization_id:
                return True
            organization = organization_id
        return user_has_organization_role(
            request.user,
            organization,
            {TENANT_SUPER_ADMIN}
        )

    def has_object_permission(self, request, view, obj):
        organization = getattr(obj, "organization", None) or getattr(obj, "organization_id", None)
        return user_has_organization_role(
            request.user,
            organization,
            {TENANT_SUPER_ADMIN}
        )


class IsOwnerOrReadOnly(permissions.BasePermission):
    def has_object_permission(self, request, view, obj):
        if request.method in permissions.SAFE_METHODS:
            return True
        return obj.user == request.user


class IsSupportStaff(permissions.BasePermission):
    def has_permission(self, request, view):
        return (
            user_has_platform_role(
                request.user,
                {PLATFORM_SYSTEM_ADMIN, "Support Engineer", "Operations"}
            ) or
            request.user.is_staff or
            request.user.is_superuser
        )
