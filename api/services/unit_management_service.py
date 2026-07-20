from django.db.models import Count, Q

from api.models import (
    AttendanceSession,
    AudienceMember,
    OrganizationAudience,
    OrganizationSubscription,
    OrganizationUserRole,
    OrganizationUsers,
    TenantAuditLog,
    Unit,
)
from api.permissions import (
    TENANT_AUDIENCE_ADMIN,
    TENANT_SUPER_ADMIN,
    TENANT_UNIT_ADMIN,
    get_active_membership,
    get_user_organization_role_assignments,
    user_has_organization_role,
)
from api.serializers import UnitAudienceListItemSerializer
from api.services.plan_enforcement_service import get_plan_limits, get_usage_counts


UNIT_SORT_FIELDS = {
    "name": "name",
    "createdAt": "created_at",
    "status": "status",
    "totalUsers": "total_users",
    "totalAudiences": "total_audiences",
    "activeSessions": "active_sessions",
}

USER_SORT_FIELDS = {
    "name": "user__first_name",
    "email": "user__email",
    "joinedAt": "joined_at",
    "status": "membership_status",
}

AUDIENCE_SORT_FIELDS = {
    "name": "name",
    "createdAt": "created_at",
    "status": "is_archived",
    "members": "total_members",
}

AUDIT_SORT_FIELDS = {
    "createdAt": "created_at",
    "action": "action",
    "result": "result",
}


def get_visible_units(user, organization):
    if user_has_organization_role(user, organization, {TENANT_SUPER_ADMIN}):
        return Unit.objects.filter(organization=organization)

    membership = get_active_membership(user, organization=organization)
    if not membership:
        return Unit.objects.none()

    role_assignments = get_user_organization_role_assignments(user, organization)
    unit_ids = set(
        role_assignments.filter(
            role__name=TENANT_UNIT_ADMIN,
            unit__isnull=False,
        ).values_list("unit_id", flat=True)
    )

    audience_unit_ids = OrganizationAudience.objects.filter(
        organization=organization,
        audience_id__in=role_assignments.filter(
            role__name=TENANT_AUDIENCE_ADMIN,
            audience__isnull=False,
        ).values_list("audience_id", flat=True),
    ).values_list("unit_id", flat=True)
    unit_ids.update(audience_unit_ids)

    if membership.unit_id:
        unit_ids.add(membership.unit_id)

    if not unit_ids:
        return Unit.objects.none()
    return Unit.objects.filter(organization=organization, unit_id__in=unit_ids)


def get_allowed_actions(user, organization, unit):
    is_super_admin = user_has_organization_role(user, organization, {TENANT_SUPER_ADMIN})
    is_unit_admin = user_has_organization_role(user, organization, {TENANT_UNIT_ADMIN}, unit=unit)
    is_audience_admin = user_has_organization_role(user, organization, {TENANT_AUDIENCE_ADMIN}, unit=unit)
    can_view = is_super_admin or is_unit_admin or is_audience_admin
    return {
        "view": can_view,
        "edit": is_super_admin,
        "archive": is_super_admin,
        "restore": is_super_admin and unit.status == "archived",
        "delete": is_super_admin and unit.status == "archived",
        "assign_admin": is_super_admin,
        "remove_admin": is_super_admin,
        "view_users": can_view,
        "move_users": is_super_admin or is_unit_admin,
        "view_audiences": can_view,
        "create_audience": is_super_admin or is_unit_admin,
        "export_report": is_super_admin or is_unit_admin,
        "view_audit_logs": is_super_admin or is_unit_admin,
    }


def annotate_unit_queryset(queryset):
    return queryset.annotate(
        total_users=Count(
            "organizationusers",
            filter=Q(
                organizationusers__membership_status="active",
                organizationusers__is_active=True,
            ),
            distinct=True,
        ),
        total_audiences=Count(
            "audiences",
            filter=Q(audiences__is_archived=False),
            distinct=True,
        ),
        active_sessions=Count(
            "attendance_sessions",
            filter=Q(attendance_sessions__status="active"),
            distinct=True,
        ),
    )


def _admin_assignments_for_units(organization, unit_ids):
    assignments = OrganizationUserRole.objects.filter(
        organization=organization,
        role__name=TENANT_UNIT_ADMIN,
        unit_id__in=unit_ids,
    ).select_related("user", "unit")

    membership_map = {
        (membership.user_id, membership.unit_id): membership
        for membership in OrganizationUsers.objects.filter(
            organization=organization,
            unit_id__in=unit_ids,
            membership_status="active",
            is_active=True,
        ).select_related("user")
    }

    grouped = {unit_id: [] for unit_id in unit_ids}
    for assignment in assignments:
        membership = membership_map.get((assignment.user_id, assignment.unit_id))
        display_name = " ".join(filter(None, [assignment.user.first_name, assignment.user.last_name])).strip()
        grouped.setdefault(assignment.unit_id, []).append({
            "user_id": assignment.user_id,
            "membership_id": getattr(membership, "id", None),
            "email": assignment.user.email,
            "username": assignment.user.username,
            "first_name": assignment.user.first_name,
            "last_name": assignment.user.last_name,
            "display_name": display_name or assignment.user.username or assignment.user.email,
            "membership_status": getattr(membership, "membership_status", None),
            "user_status": "active" if assignment.user.is_active else "inactive",
            "unit_id": assignment.unit_id,
            "role_assignment_id": assignment.id,
            "is_primary_contact": False,
        })

    return grouped


def enrich_units(units, user, organization):
    units = list(units)
    admin_map = _admin_assignments_for_units(organization, [unit.unit_id for unit in units])
    for unit in units:
        admin_summary = admin_map.get(unit.unit_id, [])
        unit._assigned_admins_summary = admin_summary[:3]
        unit.critical_alerts_count = sum(1 for item in build_unit_warnings(unit, admin_summary) if item["severity"] == "critical")
        unit.health_state = build_health_state(unit, admin_summary)
        unit.available_actions = get_allowed_actions(user, organization, unit)
    return units


def build_unit_warnings(unit, assigned_admins=None):
    assigned_admins = assigned_admins if assigned_admins is not None else []
    warnings = []
    if unit.status == "active" and not assigned_admins:
        warnings.append({
            "code": "UNIT_NO_ASSIGNED_ADMIN",
            "severity": "critical",
            "message": "This active unit does not currently have an assigned unit admin.",
        })
    if unit.status == "draft":
        warnings.append({
            "code": "UNIT_DRAFT",
            "severity": "warning",
            "message": "This unit is still in draft and may not be available for operational workflows.",
        })
    if getattr(unit, "active_sessions", 0) > 0:
        warnings.append({
            "code": "UNIT_HAS_ACTIVE_SESSIONS",
            "severity": "warning",
            "message": "This unit currently has active attendance sessions.",
        })
    if getattr(unit, "critical_alerts_count", 0) > 0:
        warnings.append({
            "code": "UNIT_HAS_CRITICAL_ALERTS",
            "severity": "critical",
            "message": "This unit has governance issues that require attention.",
        })
    return warnings


def build_health_state(unit, assigned_admins=None):
    warnings = build_unit_warnings(unit, assigned_admins=assigned_admins)
    severities = {warning["severity"] for warning in warnings}
    if "critical" in severities:
        return "critical"
    if "warning" in severities:
        return "attention"
    return "healthy"


def build_plan_usage(organization):
    plan_limits = get_plan_limits(organization)
    usage = get_usage_counts(organization)
    unit_limit = plan_limits.get("max_units_allowed") or 0
    units_used = usage.get("active_units", 0)
    near_limit = bool(unit_limit and units_used >= max(unit_limit - 1, 0))
    blocked = bool(unit_limit and units_used >= unit_limit)
    return {
        "units_used": units_used,
        "unit_limit": unit_limit,
        "creation_blocked": blocked,
        "upgrade_prompt": {
            "show": near_limit or blocked,
            "variant": "blocked" if blocked else "warning" if near_limit else "none",
        },
        "subscription_status": plan_limits.get("subscription_status"),
    }


def build_filter_counts(queryset):
    base = queryset
    return {
        "all": base.count(),
        "active": base.filter(status="active").count(),
        "draft": base.filter(status="draft").count(),
        "archived": base.filter(status="archived").count(),
        "withAlerts": len([unit for unit in enrich_units(base, None, base.first().organization)]) if base.exists() else 0,
    }


def paginate_queryset(request, queryset):
    page = max(int(request.query_params.get("page", 1) or 1), 1)
    page_size = int(request.query_params.get("pageSize", request.query_params.get("page_size", 20)) or 20)
    page_size = min(max(page_size, 1), 100)
    start = (page - 1) * page_size
    end = start + page_size
    total = queryset.count()
    return queryset[start:end], {
        "page": page,
        "pageSize": page_size,
        "total": total,
        "totalPages": (total + page_size - 1) // page_size if total else 0,
        "hasNext": end < total,
        "hasPrevious": page > 1,
    }


def apply_sorting(queryset, request, allowed_fields, default="-created_at"):
    sort_by = request.query_params.get("sortBy")
    sort_order = (request.query_params.get("sortOrder") or "desc").lower()
    mapped = allowed_fields.get(sort_by)
    if not mapped:
        return queryset.order_by(default, "-unit_id")
    prefix = "" if sort_order == "asc" else "-"
    return queryset.order_by(f"{prefix}{mapped}", "-unit_id")


def get_unit_admins(unit):
    return _admin_assignments_for_units(unit.organization, [unit.unit_id]).get(unit.unit_id, [])


def get_unit_audience_preview(unit, limit=5):
    audiences = OrganizationAudience.objects.filter(
        organization=unit.organization,
        unit=unit,
        is_archived=False,
    ).annotate(
        total_members=Count("members", filter=Q(members__is_active=True), distinct=True)
    ).order_by("name", "audience_id")[:limit]
    return UnitAudienceListItemSerializer(audiences, many=True).data


def get_archive_blockers(unit):
    blockers = []
    active_users = OrganizationUsers.objects.filter(
        organization=unit.organization,
        unit=unit,
        membership_status="active",
        is_active=True,
    ).count()
    active_audiences = OrganizationAudience.objects.filter(
        organization=unit.organization,
        unit=unit,
        is_archived=False,
    ).count()
    active_sessions = AttendanceSession.objects.filter(
        organization=unit.organization,
        unit=unit,
        status="active",
    ).count()

    if active_users:
        blockers.append({
            "code": "UNIT_ARCHIVE_HAS_ACTIVE_USERS",
            "message": "Move or deactivate users in this unit before archiving.",
            "count": active_users,
        })
    if active_audiences:
        blockers.append({
            "code": "UNIT_ARCHIVE_HAS_ACTIVE_AUDIENCES",
            "message": "Archive or rehome audiences in this unit before archiving.",
            "count": active_audiences,
        })
    if active_sessions:
        blockers.append({
            "code": "UNIT_ARCHIVE_HAS_ACTIVE_SESSIONS",
            "message": "Close or cancel active sessions before archiving this unit.",
            "count": active_sessions,
        })

    return blockers


def get_unit_audit_queryset(unit):
    return TenantAuditLog.objects.filter(
        organization=unit.organization,
    ).filter(
        Q(unit=unit) |
        Q(target_entity_type="unit", target_entity_id=str(unit.unit_id)) |
        Q(audience__unit=unit)
    )
