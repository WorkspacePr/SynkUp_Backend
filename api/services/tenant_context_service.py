import re

from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework_simplejwt.authentication import JWTAuthentication

from api.models import (
    OrganizationAudience,
    OrganizationRolePermission,
    OrganizationUserRole,
    OrganizationUsers,
    Organizations,
    PlatformUserRole,
    Unit,
)
from api.services.audit_service import log_tenant_action


TENANT_ROUTE_PREFIXES = (
    "/api/v1/search/",
    "/api/subscription/",
    "/api/organizations/",
    "/api/organization-subscriptions/",
    "/api/billing/",
    "/api/subscriptions/access/",
    "/api/subscriptions/current/",
    "/api/invitations/",
    "/api/units/",
    "/api/users/",
    "/api/audiences/",
    "/api/attendance",
    "/api/v1/sessions/",
    "/api/v1/attendance/",
    "/api/reports/",
    "/api/organization-modules/",
    "/api/settings/",
)
NON_TENANT_ROUTE_PREFIXES = (
    "/api/auth/",
    "/api/api/schema/",
    "/api/api/docs/",
    "/api/api/redoc/",
)
EXPLICIT_ORG_PATH_PATTERNS = [
    re.compile(r"^/api/organizations/(?P<organization_id>\d+)(?:/|$)"),
    re.compile(r"^/api/subscriptions/access/(?P<organization_id>\d+)(?:/|$)"),
    re.compile(r"^/api/subscriptions/current/(?P<organization_id>\d+)(?:/|$)"),
]


def is_platform_route(path):
    return path.startswith("/api/system-admin/") or path.startswith("/admin/")


def is_tenant_route(path):
    if is_platform_route(path):
        return False
    if any(path.startswith(prefix) for prefix in NON_TENANT_ROUTE_PREFIXES):
        return False
    return any(path.startswith(prefix) for prefix in TENANT_ROUTE_PREFIXES)


def _is_platform_actor(user):
    if not user or not getattr(user, "is_authenticated", False):
        return False
    if getattr(user, "is_superuser", False):
        return True
    return PlatformUserRole.objects.filter(user=user).exists()


def _authenticate_request(request):
    user = getattr(request, "user", None)
    if user and getattr(user, "is_authenticated", False):
        return user, getattr(request, "auth", None)

    try:
        authenticated = JWTAuthentication().authenticate(request)
    except Exception:
        return None, None

    if not authenticated:
        return None, None

    user, token = authenticated
    request._cached_user = user
    request.user = user
    request.auth = token
    return user, token


def _get_active_memberships(user):
    if not user or not getattr(user, "is_authenticated", False):
        return OrganizationUsers.objects.none()
    return OrganizationUsers.objects.filter(
        user=user,
        is_active=True,
        membership_status="active",
        access_status="active",
    ).select_related("organization", "unit")


def _extract_claim_organization_id(token):
    if not token:
        return None
    return token.get("current_organization_id") or token.get("organization_id")


def _extract_subdomain(request):
    try:
        host = request.get_host().split(":")[0].lower()
    except Exception:
        return None

    if not host or host in {"localhost", "127.0.0.1"}:
        return None
    if host.endswith(".localhost"):
        return host.split(".")[0]

    parts = host.split(".")
    if len(parts) >= 3:
        return parts[0]
    return None


def _extract_url_organization_id(request):
    resolver_match = getattr(request, "resolver_match", None)
    if resolver_match:
        organization_id = resolver_match.kwargs.get("organization_id")
        if organization_id:
            return organization_id

    for pattern in EXPLICIT_ORG_PATH_PATTERNS:
        match = pattern.match(request.path)
        if match:
            return match.group("organization_id")
    return None


def _get_role_assignments(user, organization):
    if not user or not organization:
        return OrganizationUserRole.objects.none()
    return OrganizationUserRole.objects.filter(
        user=user,
        organization=organization,
    ).select_related("role", "unit", "audience")


def _get_permission_codes(role_assignments):
    if hasattr(role_assignments, "values_list"):
        role_ids = list(role_assignments.values_list("role_id", flat=True))
    else:
        role_ids = list({assignment.role_id for assignment in role_assignments})
    if not role_ids:
        return set()
    return set(
        OrganizationRolePermission.objects.filter(
            role_id__in=role_ids
        ).values_list("permission__code", flat=True)
    )


def _build_scope(membership, role_assignments, permission_codes, source):
    role_names = []
    unit_ids = set()
    audience_ids = set()
    has_org_wide_role = False

    for assignment in role_assignments:
        role_names.append(assignment.role.name)
        if assignment.unit_id:
            unit_ids.add(assignment.unit_id)
        if assignment.audience_id:
            audience_ids.add(assignment.audience_id)
        if assignment.unit_id is None and assignment.audience_id is None:
            has_org_wide_role = True

    return {
        "source": source,
        "membership_type": getattr(membership, "membership_type", None),
        "membership_status": getattr(membership, "membership_status", None),
        "is_primary_admin": bool(getattr(membership, "is_primary_admin", False)),
        "role_names": sorted(set(role_names)),
        "permission_codes": sorted(permission_codes),
        "unit_ids": sorted(unit_ids),
        "audience_ids": sorted(audience_ids),
        "has_org_wide_role": has_org_wide_role,
        "organization_id": getattr(getattr(membership, "organization", None), "organization_id", None),
    }


def _set_request_context(
    request,
    *,
    organization=None,
    membership=None,
    role_assignments=None,
    permission_codes=None,
    scope=None,
    error=None,
):
    request.organization = organization
    request.organization_membership = membership
    request.organization_roles = role_assignments if role_assignments is not None else []
    request.organization_permissions = permission_codes if permission_codes is not None else set()
    request.tenant_scope = scope if scope is not None else {}
    request.tenant_context_error = error


def attach_tenant_context(request):
    if (
        hasattr(request, "tenant_scope")
        and (
            getattr(request, "organization", None) is not None
            or not getattr(getattr(request, "user", None), "is_authenticated", False)
        )
    ):
        return request

    _set_request_context(request)

    user, token = _authenticate_request(request)
    path = request.path
    if not user or not getattr(user, "is_authenticated", False):
        return request

    memberships_qs = _get_active_memberships(user)
    memberships = None
    is_platform_actor = False

    claim_org_id = _extract_claim_organization_id(token)
    subdomain = _extract_subdomain(request)
    url_org_id = _extract_url_organization_id(request)

    membership = None
    organization = None
    source = None

    if claim_org_id is not None:
        membership = memberships_qs.filter(organization_id=int(claim_org_id)).first()
        if membership:
            organization = membership.organization
            source = "jwt_claim"
        else:
            _set_request_context(
                request,
                error={
                    "code": "invalid_claim_organization",
                    "message": "The token organization context is invalid for this user.",
                    "status": 403,
                },
            )
            return request

    if organization is None and subdomain:
        membership = memberships_qs.filter(organization__subdomain__iexact=subdomain).first()
        if membership:
            organization = membership.organization
            source = "subdomain"

    if organization is None and url_org_id is not None:
        is_platform_actor = _is_platform_actor(user)
        if is_platform_actor and is_tenant_route(path):
            organization = Organizations.objects.filter(organization_id=url_org_id).first()
            source = "url_organization_id"
        else:
            membership = memberships_qs.filter(organization_id=int(url_org_id)).first()
            if membership:
                organization = membership.organization
                source = "url_organization_id"
            else:
                candidate_org = Organizations.objects.filter(organization_id=url_org_id).first()
                if candidate_org:
                    _set_request_context(
                        request,
                        error={
                            "code": "organization_access_denied",
                            "message": "You do not have active membership in the requested organization.",
                            "status": 403,
                            "organization": candidate_org,
                        },
                    )
                    return request

    if organization is not None and url_org_id is not None:
        try:
            requested_url_org_id = int(url_org_id)
        except (TypeError, ValueError):
            requested_url_org_id = None

        if (
            requested_url_org_id is not None
            and organization.organization_id != requested_url_org_id
            and not (is_platform_actor and is_tenant_route(path))
        ):
            candidate_org = Organizations.objects.filter(organization_id=requested_url_org_id).first()
            _set_request_context(
                request,
                error={
                    "code": "organization_context_mismatch",
                    "message": "Resolved tenant context does not match the requested organization.",
                    "status": 403,
                    "organization": candidate_org or organization,
                },
            )
            return request

    if organization is None:
        memberships = list(memberships_qs)
        if len(memberships) == 1:
            membership = memberships[0]
            organization = membership.organization
            source = "single_membership_fallback"
        elif len(memberships) > 1 and is_tenant_route(path):
            _set_request_context(
                request,
                error={
                    "code": "multiple_organizations",
                    "message": "Multiple active organizations found. Select an organization context.",
                    "status": 400,
                },
            )
            return request
        else:
            return request

    role_assignments = list(_get_role_assignments(user, organization))
    permission_codes = _get_permission_codes(role_assignments) if role_assignments else set()

    if membership is None:
        if memberships is None:
            memberships = list(memberships_qs)
        membership = next((m for m in memberships if m.organization_id == organization.organization_id), None)

    scope = _build_scope(membership, role_assignments, permission_codes, source)
    _set_request_context(
        request,
        organization=organization,
        membership=membership,
        role_assignments=role_assignments,
        permission_codes=permission_codes,
        scope=scope,
    )
    return request


def resolve_organization_from_request(request):
    attach_tenant_context(request)
    return getattr(request, "organization", None)


def get_request_membership(request):
    attach_tenant_context(request)
    return getattr(request, "organization_membership", None)


def get_request_org_roles(request):
    attach_tenant_context(request)
    return getattr(request, "organization_roles", [])


def get_request_org_permissions(request):
    attach_tenant_context(request)
    return getattr(request, "organization_permissions", set())


def _log_denied_tenant_context(request, message, organization=None, metadata=None):
    if not organization:
        organization = getattr(request, "organization", None)
    if not organization:
        tenant_error = getattr(request, "tenant_context_error", None) or {}
        organization = tenant_error.get("organization")
    if organization and getattr(request, "user", None) and getattr(request.user, "is_authenticated", False):
        log_tenant_action(
            organization=organization,
            actor_user=request.user,
            action="Denied tenant context resolution",
            action_category="tenant_context",
            target_entity_type="organization",
            target_entity_id=organization.organization_id,
            target_display=organization.name,
            result="denied",
            reason=message,
            request=request,
            metadata=metadata or {},
        )


def require_tenant_context(request, *, allow_platform=False):
    attach_tenant_context(request)

    organization = getattr(request, "organization", None)
    membership = getattr(request, "organization_membership", None)
    tenant_error = getattr(request, "tenant_context_error", None) or {}
    user = getattr(request, "user", None)

    if organization is None:
        message = tenant_error.get(
            "message",
            "Organization context is required for this route.",
        )
        _log_denied_tenant_context(request, message, metadata={"path": request.path})
        if tenant_error.get("status") == 403:
            raise PermissionDenied(message)
        raise ValidationError({"organization": message})

    if membership is None:
        if allow_platform and _is_platform_actor(user):
            return organization
        message = "You do not have active membership in the resolved organization."
        _log_denied_tenant_context(request, message, organization=organization, metadata={"path": request.path})
        raise PermissionDenied(message)

    return organization


def _coerce_request_value(request, field_name):
    if not hasattr(request, "data"):
        return None
    return request.data.get(field_name)


def validate_request_organization_match(request, field_names=("organization_id", "organization")):
    organization = require_tenant_context(request)
    provided_value = None
    for field_name in field_names:
        value = _coerce_request_value(request, field_name)
        if value not in (None, ""):
            provided_value = value
            break

    if provided_value in (None, ""):
        return organization

    try:
        provided_organization_id = int(provided_value)
    except (TypeError, ValueError):
        raise ValidationError({field_name: "Organization identifier must be an integer."})

    if provided_organization_id != organization.organization_id:
        message = "Payload organization_id does not match resolved tenant context."
        _log_denied_tenant_context(
            request,
            message,
            organization=organization,
            metadata={"provided_organization_id": provided_organization_id},
        )
        raise PermissionDenied(message)

    return organization


def validate_unit_in_request(request, field_names=("unit", "unit_id", "invited_unit", "invited_unit_id")):
    organization = require_tenant_context(request)
    for field_name in field_names:
        raw_value = _coerce_request_value(request, field_name)
        if raw_value in (None, ""):
            continue
        unit = Unit.objects.filter(unit_id=raw_value).first()
        if not unit:
            raise ValidationError({field_name: "Unit not found."})
        if unit.organization_id != organization.organization_id:
            message = "Selected unit does not belong to the resolved organization."
            _log_denied_tenant_context(
                request,
                message,
                organization=organization,
                metadata={"unit_id": unit.unit_id},
            )
            raise PermissionDenied(message)
        return unit
    return None


def validate_audience_in_request(request, field_names=("audience", "audience_id", "invited_audience", "invited_audience_id")):
    organization = require_tenant_context(request)
    for field_name in field_names:
        raw_value = _coerce_request_value(request, field_name)
        if raw_value in (None, ""):
            continue
        audience = OrganizationAudience.objects.filter(audience_id=raw_value).select_related("unit").first()
        if not audience:
            raise ValidationError({field_name: "Audience not found."})
        if audience.organization_id != organization.organization_id:
            message = "Selected audience does not belong to the resolved organization."
            _log_denied_tenant_context(
                request,
                message,
                organization=organization,
                metadata={"audience_id": audience.audience_id},
            )
            raise PermissionDenied(message)
        return audience
    return None


def validate_tenant_payload_scope(request):
    organization = validate_request_organization_match(request)
    unit = validate_unit_in_request(request)
    audience = validate_audience_in_request(request)
    if audience and unit and audience.unit_id != unit.unit_id:
        message = "Selected audience does not belong to the selected unit."
        _log_denied_tenant_context(
            request,
            message,
            organization=organization,
            metadata={"unit_id": unit.unit_id, "audience_id": audience.audience_id},
        )
        raise PermissionDenied(message)
    return organization
