"""
Module Service Layer

Handles:
- Listing modules (with filters)
- Activating / deactivating modules
- Emergency suspension
- Tenant-level availability enforcement
- Module rollout (all tenants, selected, tier-based)

Views should call these functions and return responses.
All state-changing operations write to ActivityLogs.
"""

import logging
from django.db import transaction
from django.utils import timezone

from api.models import (
    Modules,
    OrganizationModules,
    Organizations,
    OrganizationSubscription,
    ActivityLogs,
    PlanModule,
)

logger = logging.getLogger(__name__)


# ============================================================
# LIST MODULES
# ============================================================

def list_modules(params):
    """
    Returns all modules with optional filters.

    Query params supported:
    - status: 'active' | 'inactive' | 'all' (default: all)
    - search: string matched against module_name
    """

    queryset = Modules.objects.all().order_by('module_id')

    status_filter = params.get('status')
    search = params.get('search')

    if status_filter == 'active':
        queryset = queryset.filter(is_active=True)
    elif status_filter == 'inactive':
        queryset = queryset.filter(is_active=False)

    if search:
        queryset = queryset.filter(module_name__icontains=search)

    return queryset


# ============================================================
# GET SINGLE MODULE
# ============================================================

def get_module_or_error(module_id):
    """
    Fetches a module by ID.
    Returns (module, None) on success or (None, error_dict) on failure.
    """
    try:
        return Modules.objects.get(module_id=module_id), None
    except Modules.DoesNotExist:
        return None, {"error": f"Module with id '{module_id}' not found"}


# ============================================================
# ACTIVATE MODULE
# ============================================================

def activate_module(module, reason, admin_user):
    """
    Sets module is_active = True.
    Logs the action.

    Does NOT automatically re-enable OrganizationModules —
    those were individually disabled and should be re-enabled
    per org, not globally.

    Returns (response_dict, status_code).
    """

    if module.is_active:
        return {"error": "Module is already active"}, 400

    module.is_active = True
    module.save(update_fields=['is_active', 'updated_at'])

    _log(
        user=admin_user,
        action=f"Activated module '{module.module_name}'",
        log_type="module",
        reason=reason
    )

    logger.info(
        "Module activated: id=%s name=%s by=%s",
        module.module_id, module.module_name, admin_user.email
    )

    return {
        "message": f"Module '{module.module_name}' activated successfully",
        "module_id": module.module_id,
        "is_active": module.is_active,
    }, 200


# ============================================================
# DEACTIVATE MODULE
# ============================================================

@transaction.atomic
def deactivate_module(module, reason, admin_user):
    """
    Sets module is_active = False.
    Also disables the module for ALL organizations that have it enabled.
    Logs the action.

    Returns (response_dict, status_code).
    """

    if not module.is_active:
        return {"error": "Module is already inactive"}, 400

    # Disable for all orgs
    affected_count = OrganizationModules.objects.filter(
        module=module,
        is_enabled=True
    ).update(is_enabled=False)

    module.is_active = False
    module.save(update_fields=['is_active', 'updated_at'])

    _log(
        user=admin_user,
        action=(
            f"Deactivated module '{module.module_name}'. "
            f"Disabled for {affected_count} organization(s). Reason: {reason}"
        ),
        log_type="module",
        reason=reason
    )

    logger.info(
        "Module deactivated: id=%s name=%s affected_orgs=%d by=%s",
        module.module_id, module.module_name, affected_count, admin_user.email
    )

    return {
        "message": f"Module '{module.module_name}' deactivated successfully",
        "module_id": module.module_id,
        "is_active": module.is_active,
        "organizations_affected": affected_count,
    }, 200


# ============================================================
# EMERGENCY SUSPEND
# ============================================================

@transaction.atomic
def emergency_suspend(module, reason, admin_user):
    """
    Immediately disables a module platform-wide.
    Used during incidents or instability.

    Difference from deactivate_module:
    - Marks it as an emergency in the log
    - Disables even already-inactive modules' org records
      (to ensure no stale is_enabled=True records exist)

    Returns (response_dict, status_code).
    """

    # Force-disable ALL OrganizationModules for this module regardless of current state
    affected_count = OrganizationModules.objects.filter(
        module=module
    ).update(is_enabled=False)

    was_active = module.is_active
    module.is_active = False
    module.save(update_fields=['is_active', 'updated_at'])

    _log(
        user=admin_user,
        action=(
            f"[EMERGENCY SUSPEND] Module '{module.module_name}' suspended platform-wide. "
            f"Was active: {was_active}. "
            f"Affected {affected_count} org record(s). Reason: {reason}"
        ),
        log_type="module_emergency",
        reason=reason
    )

    logger.warning(
        "EMERGENCY SUSPEND: module id=%s name=%s by=%s affected_orgs=%d",
        module.module_id, module.module_name, admin_user.email, affected_count
    )

    return {
        "message": f"Module '{module.module_name}' has been emergency suspended platform-wide",
        "module_id": module.module_id,
        "is_active": module.is_active,
        "organizations_affected": affected_count,
    }, 200


# ============================================================
# MODULE ROLLOUT
# ============================================================

@transaction.atomic
def rollout_module(module, strategy, admin_user, org_ids=None, plan_names=None, beta=False):
    """
    Enables a module for organizations based on a rollout strategy.

    Strategies:
    - 'all_tenants'       — enable for every non-deleted org
    - 'selected_tenants'  — enable only for org_ids provided
    - 'tier_based'        — enable for orgs on specific plan(s)

    Args:
        module      : Modules instance
        strategy    : str — one of the three above
        admin_user  : Users instance performing the rollout
        org_ids     : list[int] — required for 'selected_tenants'
        plan_names  : list[str] — required for 'tier_based'
        beta        : bool — tag the rollout as beta in the log

    Returns (response_dict, status_code).
    """

    if not module.is_active:
        return {
            "error": "Cannot rollout an inactive module. Activate it first."
        }, 400

    VALID_STRATEGIES = ('all_tenants', 'selected_tenants', 'tier_based')

    if strategy not in VALID_STRATEGIES:
        return {
            "error": f"Invalid strategy. Choose from: {', '.join(VALID_STRATEGIES)}"
        }, 400

    # --- Resolve target organizations ---
    if strategy == 'all_tenants':
        target_orgs = Organizations.objects.exclude(status='deleted')

    elif strategy == 'selected_tenants':
        if not org_ids:
            return {"error": "'org_ids' is required for 'selected_tenants' strategy"}, 400
        target_orgs = Organizations.objects.filter(
            organization_id__in=org_ids
        ).exclude(status='deleted')

    elif strategy == 'tier_based':
        if not plan_names:
            return {"error": "'plan_names' is required for 'tier_based' strategy"}, 400
        # Get orgs subscribed to the specified plans
        subscribed_org_ids = OrganizationSubscription.objects.filter(
            plan__plan__in=plan_names
        ).values_list('organization_id', flat=True)
        target_orgs = Organizations.objects.filter(
            organization_id__in=subscribed_org_ids
        ).exclude(status='deleted')

    # --- Enable module for each target org ---
    enabled_count = 0
    already_enabled_count = 0

    for org in target_orgs:
        obj, created = OrganizationModules.objects.get_or_create(
            organization=org,
            module=module,
            defaults={'is_enabled': True}
        )
        if not created and not obj.is_enabled:
            obj.is_enabled = True
            obj.save(update_fields=['is_enabled', 'updated_at'])
            enabled_count += 1
        elif created:
            enabled_count += 1
        else:
            already_enabled_count += 1

    beta_tag = " [BETA]" if beta else ""

    _log(
        user=admin_user,
        action=(
            f"Module rollout{beta_tag}: '{module.module_name}' — "
            f"strategy='{strategy}', enabled for {enabled_count} org(s), "
            f"{already_enabled_count} already had it."
        ),
        log_type="module_rollout",
        reason=f"Rollout strategy: {strategy}{beta_tag}"
    )

    logger.info(
        "Module rollout: id=%s name=%s strategy=%s enabled=%d by=%s",
        module.module_id, module.module_name, strategy, enabled_count, admin_user.email
    )

    return {
        "message": f"Module '{module.module_name}' rolled out successfully",
        "module_id": module.module_id,
        "strategy": strategy,
        "beta": beta,
        "organizations_enabled": enabled_count,
        "organizations_already_enabled": already_enabled_count,
    }, 200


# ============================================================
# MODULE AVAILABILITY — PER ORGANIZATION
# ============================================================

def get_module_availability(org):
    """
    Returns availability status for every registered module
    for a given organization.

    Availability logic:
    1. Module must be globally active (Modules.is_active)
    2. Module must be included in the org's subscription plan (PlanModule)
    3. OrganizationModules.is_enabled must be True for that org

    Returns a list of dicts, one per module.
    """

    all_modules = Modules.objects.all().order_by('module_id')

    # Get org's plan
    subscription = OrganizationSubscription.objects.filter(
        organization=org
    ).select_related('plan').first()

    plan = subscription.plan if subscription else None

    # Modules included in this plan
    plan_module_ids = set(
        PlanModule.objects.filter(plan=plan).values_list('module_id', flat=True)
    ) if plan else set()

    # Modules explicitly enabled for this org
    org_module_map = {
        om.module_id: om.is_enabled
        for om in OrganizationModules.objects.filter(organization=org)
    }

    result = []
    for module in all_modules:
        globally_active = module.is_active
        in_plan = module.module_id in plan_module_ids
        org_enabled = org_module_map.get(module.module_id, False)

        # Available = all three conditions met
        available = globally_active and in_plan and org_enabled

        result.append({
            "module_id": module.module_id,
            "module_name": module.module_name,
            "description": module.description,
            "globally_active": globally_active,
            "in_plan": in_plan,
            "org_enabled": org_enabled,
            "available": available,
        })

    return result


# ============================================================
# INTERNAL HELPER
# ============================================================

def _log(user, action, log_type, reason=None):
    """
    Writes an entry to ActivityLogs.
    reason is appended to action if not already included.
    """
    ActivityLogs.objects.create(
        user=user,
        action=action,
        log_type=log_type,
        timestamp=timezone.now().isoformat(),
    )