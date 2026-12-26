from django.utils import timezone
from django.db import connection
from rest_framework.exceptions import APIException

from api.models import (
    Invitations,
    Modules,
    OrganizationModules,
    OrganizationSubscription,
    OrganizationUsers,
    PlanModule,
    Unit,
)
from api.services.audit_service import log_tenant_action
from api.services.trial_policy import access_plan, TRIAL_MODULES


WRITE_ALLOWED_SUBSCRIPTION_STATUSES = {"active", "trial", "grace"}
BLOCKED_WRITE_SUBSCRIPTION_STATUSES = {
    "trial_expired",
    "subscription_expired",
    "cancelled",
    "suspended",
    "expired",
}

ACTION_MODULES = {
    "create_member": "User Management",
    "accept_invitation": "User Management",
    "create_invitation": "User Management",
    "create_unit": "User Management",
    "create_audience": "User Management",
    "create_attendance_session": "Attendance",
    "create_attendance_record": "Attendance",
    "scan_attendance_record": "Attendance",
    "create_report": "Reports",
    "export_report": "Reports",
}


class PlanEnforcementError(APIException):
    status_code = 403
    default_code = "plan_enforcement"
    default_detail = {"message": "Action blocked by plan enforcement."}

    def __init__(self, detail, status_code=403):
        self.status_code = status_code
        self.detail = detail


def _normalize_module_name(value):
    if value is None:
        return None
    return str(value).strip().lower().replace("_", " ")


def _effective_subscription_status(subscription):
    if not subscription:
        return "subscription_expired"

    status = (subscription.status or "").strip().lower()
    if status == "expired":
        return "subscription_expired"

    if status == "cancelled" and subscription.current_period_ends_at and subscription.current_period_ends_at > timezone.now():
        return "active"

    if status == "past_due":
        if subscription.grace_ends_at and subscription.grace_ends_at > timezone.now():
            return "grace"
        return "subscription_expired"

    if status == "trial":
        return 'trial' if subscription.trial_ends_at and subscription.trial_ends_at > timezone.now() else 'trial_expired'

    paid_end = subscription.expires_at or subscription.current_period_ends_at or subscription.next_billing_date
    if paid_end and paid_end <= timezone.now():
        if subscription.grace_ends_at and subscription.grace_ends_at > timezone.now() and not subscription.cancel_at_period_end:
            return "grace"
        return "subscription_expired"

    if subscription.cancel_at_period_end and subscription.current_period_ends_at and subscription.current_period_ends_at <= timezone.now():
        return "subscription_expired"

    return status


def _build_error(
    *,
    code,
    message,
    reason,
    current_usage=None,
    limit=None,
    upgrade_required=True,
    suggested_action=None,
    extra=None,
):
    payload = {
        "code": code,
        "subscription_url": "/dashboard/subscription",
        "message": message,
        "reason": reason,
        "current_usage": current_usage,
        "limit": limit,
        "upgrade_required": upgrade_required,
        "suggested_action": suggested_action,
    }
    if extra:
        payload.update(extra)
    return payload


def _audit_denial(organization, action, payload, user=None, request=None, metadata=None):
    reason = payload.get("reason")
    category = "subscription_enforcement" if reason == "subscription_status" else "plan_limit"
    audit_metadata = dict(metadata or {})
    audit_metadata.update(
        {
            "error_code": payload.get("code"),
            "current_usage": payload.get("current_usage"),
            "limit": payload.get("limit"),
            "upgrade_required": payload.get("upgrade_required"),
            "suggested_action": payload.get("suggested_action"),
        }
    )
    module = audit_metadata.get("module")
    if isinstance(module, Modules):
        audit_metadata["module"] = module.module_id
    log_tenant_action(
        organization=organization,
        actor_user=user,
        action=f"Denied {action}",
        action_category=category,
        target_entity_type="organization",
        target_entity_id=organization.organization_id,
        target_display=organization.name,
        result="denied",
        reason=payload.get("message"),
        request=request,
        metadata=audit_metadata,
    )


def get_upgrade_context(organization, reason):
    plan_name = None
    subscription = get_active_subscription(organization)
    if subscription and subscription.plan:
        plan_name = subscription.plan.plan

    suggestions = {
        "user_limit": "Upgrade your plan to add more users.",
        "unit_limit": "Upgrade your plan to create more units.",
        "subscription_status": "Renew or upgrade your subscription to continue tenant write actions.",
        "module_inactive": "Contact support or wait for the module to be reactivated globally.",
        "plan_module_missing": "Upgrade your plan to access this feature.",
        "organization_module_disabled": "Enable this module for your organization before using the feature.",
    }
    return {
        "current_plan": plan_name,
        "suggested_action": suggestions.get(reason, "Upgrade your plan or renew your subscription."),
    }


def get_active_subscription(organization):
    return OrganizationSubscription.objects.filter(
        organization=organization
    ).select_related("plan").first()


def get_plan_limits(organization):
    subscription = get_active_subscription(organization)
    plan = access_plan(subscription)
    if not plan:
        return {
            "subscription_status": _effective_subscription_status(subscription),
            "plan": None,
            "max_users_allowed": 0,
            "max_units_allowed": 0,
            "modules": [],
        }

    return {
        "subscription_status": _effective_subscription_status(subscription),
        "plan": plan,
        "max_users_allowed": plan.max_users_allowed,
        "max_units_allowed": plan.max_units_allowed,
        "modules": sorted(TRIAL_MODULES) if subscription.status == 'trial' else list(
            subscription.plan.modules.order_by("module_name").values_list("module_name", flat=True)
        ),
    }


def get_usage_counts(organization):
    return {
        "active_users": OrganizationUsers.objects.filter(
            organization=organization,
            membership_status="active",
            is_active=True,
        ).count(),
        "pending_invites": Invitations.objects.filter(
            organization=organization,
            status=Invitations.STATUS_PENDING,
            expires_at__gt=timezone.now(),
        ).exclude(invited_email__in=OrganizationUsers.objects.filter(
            organization=organization, membership_status='active', is_active=True,
        ).values('user__email')).count(),
        "active_units": Unit.objects.filter(
            organization=organization,
            is_archived=False,
        ).count(),
    }


def check_subscription_can_write(organization, action=None):
    subscription = get_active_subscription(organization)
    effective_status = _effective_subscription_status(subscription)
    if effective_status in WRITE_ALLOWED_SUBSCRIPTION_STATUSES:
        return True, None

    upgrade = get_upgrade_context(organization, "subscription_status")
    code = effective_status if effective_status in {'trial_expired', 'subscription_expired'} else 'subscription_expired'
    return False, _build_error(
        code=code,
        message=f"Your subscription status '{effective_status}' does not allow this write action.",
        reason="subscription_status",
        current_usage=None,
        limit=None,
        upgrade_required=True,
        suggested_action=upgrade["suggested_action"],
        extra={
            "subscription_status": effective_status,
            "action": action,
        },
    )


def check_user_limit(organization, additional_count=1):
    limits = get_plan_limits(organization)
    usage = get_usage_counts(organization)
    limit = limits["max_users_allowed"]
    projected_usage = usage["active_users"] + additional_count

    if not limit or projected_usage <= limit:
        return True, None

    upgrade = get_upgrade_context(organization, "user_limit")
    return False, _build_error(
        code="plan_limit_reached",
        message=f"Your current plan allows up to {limit} active users.",
        reason="user_limit",
        current_usage=usage["active_users"],
        limit=limit,
        upgrade_required=True,
        suggested_action=upgrade["suggested_action"],
    )


def check_unit_limit(organization, additional_count=1):
    limits = get_plan_limits(organization)
    usage = get_usage_counts(organization)
    limit = limits["max_units_allowed"]
    projected_usage = usage["active_units"] + additional_count

    if not limit or projected_usage <= limit:
        return True, None

    upgrade = get_upgrade_context(organization, "unit_limit")
    return False, _build_error(
        code="plan_limit_reached",
        message=f"Your current plan allows up to {limit} active units.",
        reason="unit_limit",
        current_usage=usage["active_units"],
        limit=limit,
        upgrade_required=True,
        suggested_action=upgrade["suggested_action"],
    )


def _resolve_module(module_code_or_name):
    if isinstance(module_code_or_name, Modules):
        return module_code_or_name
    if module_code_or_name is None:
        return None

    try:
        return Modules.objects.filter(module_id=int(module_code_or_name)).first()
    except (TypeError, ValueError):
        pass

    normalized = _normalize_module_name(module_code_or_name)
    for module in Modules.objects.all():
        if _normalize_module_name(module.module_name) == normalized:
            return module
    return None


def _check_module_prerequisites(organization, module_code_or_name):
    module = _resolve_module(module_code_or_name)
    if not module:
        return None, _build_error(
            code="MODULE_NOT_FOUND",
            message="The requested module could not be resolved.",
            reason="module_not_found",
            upgrade_required=False,
            suggested_action="Contact support if this module should exist.",
        )

    if not module.is_active:
        upgrade = get_upgrade_context(organization, "module_inactive")
        return module, _build_error(
            code="MODULE_INACTIVE_GLOBAL",
            message=f"The {module.module_name} module is currently inactive platform-wide.",
            reason="module_inactive",
            upgrade_required=False,
            suggested_action=upgrade["suggested_action"],
        )

    subscription = get_active_subscription(organization)
    plan = getattr(subscription, "plan", None)
    feature = {'Attendance': 'attendance', 'Reports': 'reports', 'Notifications': 'notifications',
               'User Management': 'user_management', 'Settings': 'advanced_admin'}.get(module.module_name)
    entitlements = getattr(plan, 'entitlements', {}) or {}
    in_plan = (module.module_name in TRIAL_MODULES if subscription and subscription.status == 'trial'
               else bool(plan and PlanModule.objects.filter(plan=plan, module=module).exists())
               and (not feature or entitlements.get(feature, True)))
    if not in_plan:
        upgrade = get_upgrade_context(organization, "plan_module_missing")
        return module, _build_error(
            code="feature_not_in_plan",
            message=f"The {module.module_name} module is not included in your current plan.",
            reason="plan_module_missing",
            upgrade_required=True,
            suggested_action=upgrade["suggested_action"],
        )

    return module, None


def check_module_available(organization, module_code_or_name):
    module, error = _check_module_prerequisites(organization, module_code_or_name)
    if error:
        return False, error

    org_module = OrganizationModules.objects.filter(
        organization=organization,
        module=module,
    ).first()
    if not org_module or not org_module.is_enabled:
        upgrade = get_upgrade_context(organization, "organization_module_disabled")
        return False, _build_error(
            code="ORGANIZATION_MODULE_DISABLED",
            message=f"The {module.module_name} module is not enabled for this organization.",
            reason="organization_module_disabled",
            upgrade_required=False,
            suggested_action=upgrade["suggested_action"],
        )

    allowed, subscription_error = check_subscription_can_write(organization, action=f"module:{module.module_name}")
    if not allowed:
        return False, subscription_error

    return True, {"module": module, "organization_module": org_module}


def _raise_enforcement_error(organization, action, payload, user=None, request=None, metadata=None, status_code=403):
    _audit_denial(organization, action, payload, user=user, request=request, metadata=metadata)
    raise PlanEnforcementError(payload, status_code=status_code)


def enforce_plan_limit_or_raise(organization, action, user=None, request=None, metadata=None):
    metadata = dict(metadata or {})
    # Keep this lock until the surrounding creation transaction commits.
    # HTTP tenant writes acquire the same lock before dispatch (including bulk).
    if connection.in_atomic_block:
        from api.models import Organizations
        Organizations.objects.select_for_update().get(pk=organization.pk)

    allowed, subscription_error = check_subscription_can_write(organization, action=action)
    if not allowed:
        _raise_enforcement_error(
            organization,
            action,
            subscription_error,
            user=user,
            request=request,
            metadata=metadata,
        )

    if action == "create_member" or action == "accept_invitation":
        allowed, error = check_user_limit(organization, additional_count=1)
        if not allowed:
            _raise_enforcement_error(organization, action, error, user=user, request=request, metadata=metadata)

    elif action == "create_invitation":
        usage = get_usage_counts(organization)
        limit = get_plan_limits(organization)["max_users_allowed"]
        projected_usage = usage["active_users"] + usage["pending_invites"] + 1
        if limit and projected_usage > limit:
            upgrade = get_upgrade_context(organization, "user_limit")
            error = _build_error(
                code="plan_limit_reached",
                message=f"Your current plan allows up to {limit} active users.",
                reason="user_limit",
                current_usage=usage["active_users"] + usage["pending_invites"],
                limit=limit,
                upgrade_required=True,
                suggested_action=upgrade["suggested_action"],
            )
            _raise_enforcement_error(organization, action, error, user=user, request=request, metadata=metadata)

    elif action == "create_unit":
        allowed, error = check_unit_limit(organization, additional_count=1)
        if not allowed:
            _raise_enforcement_error(organization, action, error, user=user, request=request, metadata=metadata)

    if action in ACTION_MODULES:
        module_name = ACTION_MODULES.get(action)
        allowed, module_result = check_module_available(organization, module_name)
        if not allowed:
            _raise_enforcement_error(organization, action, module_result, user=user, request=request, metadata=metadata)

    if action == "enable_organization_module":
        module = metadata.get("module")
        resolved_module, error = _check_module_prerequisites(organization, module)
        if error:
            _raise_enforcement_error(organization, action, error, user=user, request=request, metadata=metadata)
        metadata["module_name"] = resolved_module.module_name

    return True
