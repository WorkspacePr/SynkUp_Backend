from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from api.models import (
    ActivityLogs,
    AudienceMember,
    Invitations,
    ONBOARDING_STEP_DEFINITIONS,
    OrganizationOnboarding,
    OrganizationOnboardingStep,
    OrganizationAudience,
    OrganizationSubscription,
    OrganizationUsers,
    Unit,
)
from api.permissions import TENANT_SUPER_ADMIN
from api.services.plan_enforcement_service import (
    WRITE_ALLOWED_SUBSCRIPTION_STATUSES,
    check_module_available,
    get_active_subscription,
)
from api.services.audit_service import log_tenant_action


AUTO_COMPLETED_STEP_KEYS = {
    "organization_profile",
    "primary_admin",
    "plan_selection",
}
ADMIN_ROLE_NAMES = {
    TENANT_SUPER_ADMIN,
    "Unit Admin",
    "Audience Admin",
    "Read-Only Admin",
}
ONBOARDING_ADMIN_INVITE_ROLE_NAMES = ADMIN_ROLE_NAMES
ORGANIZATION_PROFILE_REQUIRED_FIELDS = {
    "name": "Organization name is required.",
    "organization_type": "Organization type is required.",
    "official_email": "Official email is required.",
    "subdomain": "Subdomain is required.",
}
OPTIONAL_ONBOARDING_STEP_KEYS = {"admin_invites"}


def _step_definition_map():
    return {
        key: {"order": order, "required": required}
        for key, order, required in ONBOARDING_STEP_DEFINITIONS
    }


def _ordered_step_keys():
    return [step_key for step_key, _, _ in ONBOARDING_STEP_DEFINITIONS]


def _get_onboarding_or_initialize(organization, started_by=None):
    onboarding = OrganizationOnboarding.objects.filter(
        organization=organization
    ).prefetch_related("steps").first()
    if onboarding:
        return onboarding
    return initialize_onboarding_for_organization(organization, started_by)


def _next_available_step(onboarding):
    steps = list(onboarding.steps.order_by("order"))
    for step in steps:
        if step.status in {
            OrganizationOnboardingStep.STATUS_ACTIVE,
            OrganizationOnboardingStep.STATUS_PENDING,
            OrganizationOnboardingStep.STATUS_BLOCKED,
        }:
            return step.step_key
    return None


def _sync_onboarding_state(onboarding):
    steps = list(onboarding.steps.order_by("order"))
    launch_step = next((step for step in steps if step.step_key == "launch"), None)
    required_steps = [step for step in steps if step.required and step.step_key != "launch"]
    required_complete = all(
        step.status == OrganizationOnboardingStep.STATUS_COMPLETED
        for step in required_steps
    )

    if launch_step and launch_step.status == OrganizationOnboardingStep.STATUS_COMPLETED:
        onboarding.status = OrganizationOnboarding.STATUS_COMPLETED
        onboarding.current_step = "launch"
        onboarding.completed_at = launch_step.completed_at or timezone.now()
    else:
        onboarding.status = (
            OrganizationOnboarding.STATUS_IN_PROGRESS
            if any(step.status != OrganizationOnboardingStep.STATUS_PENDING for step in steps)
            else OrganizationOnboarding.STATUS_NOT_STARTED
        )
        if required_complete and launch_step and launch_step.status == OrganizationOnboardingStep.STATUS_PENDING:
            launch_step.status = OrganizationOnboardingStep.STATUS_ACTIVE
            launch_step.blocked_reason = None
            launch_step.save(update_fields=["status", "blocked_reason", "updated_at"])
        onboarding.current_step = _next_available_step(onboarding)
        onboarding.completed_at = None

    onboarding.save(update_fields=["status", "current_step", "completed_at", "updated_at"])
    return onboarding


def get_missing_organization_profile_fields(organization):
    missing = []
    for field_name, message in ORGANIZATION_PROFILE_REQUIRED_FIELDS.items():
        value = getattr(organization, field_name, None)
        if value is None:
            missing.append({"code": f"missing_{field_name}", "message": message})
            continue
        if isinstance(value, str) and not value.strip():
            missing.append({"code": f"missing_{field_name}", "message": message})
    return missing


def _set_step_completed(step, user=None, metadata=None):
    step.status = OrganizationOnboardingStep.STATUS_COMPLETED
    if user is not None:
        step.completed_by = user
    step.completed_at = step.completed_at or timezone.now()
    step.blocked_reason = None
    if metadata:
        step.metadata.update(metadata)
    step.save(update_fields=[
        "status",
        "completed_by",
        "completed_at",
        "blocked_reason",
        "metadata",
        "updated_at",
    ])


def _set_step_incomplete(step, *, status_value, blocked_reason=None):
    if step.status == status_value and step.blocked_reason == blocked_reason:
        return
    step.status = status_value
    step.blocked_reason = blocked_reason
    step.save(update_fields=["status", "blocked_reason", "updated_at"])


def _build_issue(code, message, step_key, severity="error"):
    return {
        "code": code,
        "message": message,
        "step_key": step_key,
        "severity": severity,
    }


def _step_is_actionable(onboarding, step_key):
    ordered_steps = list(onboarding.steps.order_by("order"))
    for step in ordered_steps:
        if step.step_key == step_key:
            return True
        if step.required and step.status != OrganizationOnboardingStep.STATUS_COMPLETED:
            return False
    return True


def _sync_system_managed_steps(onboarding, user=None, *, sync_profile_completion=False):
    organization = onboarding.organization
    now = timezone.now()

    profile_step = onboarding.steps.filter(step_key="organization_profile").first()
    if profile_step:
        profile_missing = get_missing_organization_profile_fields(organization)
        if profile_missing:
            _set_step_incomplete(
                profile_step,
                status_value=OrganizationOnboardingStep.STATUS_ACTIVE,
                blocked_reason="; ".join(item["message"] for item in profile_missing),
            )
        elif sync_profile_completion:
            _set_step_completed(profile_step, user=user)
        elif profile_step.status != OrganizationOnboardingStep.STATUS_COMPLETED:
            _set_step_incomplete(
                profile_step,
                status_value=OrganizationOnboardingStep.STATUS_ACTIVE,
                blocked_reason=None,
            )

    primary_admin_step = onboarding.steps.filter(step_key="primary_admin").first()
    if primary_admin_step:
        primary_membership = OrganizationUsers.objects.filter(
            organization=organization,
            membership_status="active",
            is_active=True,
            is_primary_admin=True,
        ).select_related("user").first()
        if primary_membership:
            _set_step_completed(primary_admin_step, user=primary_membership.user)
        else:
            _set_step_incomplete(
                primary_admin_step,
                status_value=OrganizationOnboardingStep.STATUS_ACTIVE,
                blocked_reason="An active primary admin is required.",
            )

    plan_selection_step = onboarding.steps.filter(step_key="plan_selection").first()
    if plan_selection_step:
        subscription = OrganizationSubscription.objects.filter(
            organization=organization,
            plan__isnull=False
        ).first()
        if subscription:
            _set_step_completed(plan_selection_step, user=user, metadata={
                "subscription_status": subscription.status,
                "synced_at": now.isoformat(),
            })
        else:
            _set_step_incomplete(
                plan_selection_step,
                status_value=OrganizationOnboardingStep.STATUS_ACTIVE,
                blocked_reason="An active subscription or plan selection is required.",
            )

    unit_setup_step = onboarding.steps.filter(step_key="unit_setup").first()
    if unit_setup_step:
        active_units_count = Unit.objects.filter(
            organization=organization,
            is_archived=False,
            is_active=True,
        ).count()
        if active_units_count > 0:
            _set_step_completed(unit_setup_step, user=user, metadata={
                "active_units_count": active_units_count,
            })
        else:
            _set_step_incomplete(
                unit_setup_step,
                status_value=(
                    OrganizationOnboardingStep.STATUS_ACTIVE
                    if _step_is_actionable(onboarding, "unit_setup")
                    else OrganizationOnboardingStep.STATUS_PENDING
                ),
                blocked_reason=(
                    "At least one active unit is required."
                    if _step_is_actionable(onboarding, "unit_setup")
                    else None
                ),
            )

    admin_invites_step = onboarding.steps.filter(step_key="admin_invites").first()
    if admin_invites_step and admin_invites_step.status != OrganizationOnboardingStep.STATUS_SKIPPED:
        active_admin_invites_count = Invitations.objects.filter(
            organization=organization,
            invited_role__name__in=ONBOARDING_ADMIN_INVITE_ROLE_NAMES,
            status__in=[Invitations.STATUS_PENDING, Invitations.STATUS_ACCEPTED],
        ).count()
        if active_admin_invites_count > 0:
            _set_step_completed(admin_invites_step, user=user, metadata={
                "active_admin_invites_count": active_admin_invites_count,
            })
        else:
            _set_step_incomplete(
                admin_invites_step,
                status_value=(
                    OrganizationOnboardingStep.STATUS_ACTIVE
                    if _step_is_actionable(onboarding, "admin_invites")
                    else OrganizationOnboardingStep.STATUS_PENDING
                ),
                blocked_reason=(
                    "Invite at least one admin/member or skip this optional step."
                    if _step_is_actionable(onboarding, "admin_invites")
                    else None
                ),
            )

    audience_setup_step = onboarding.steps.filter(step_key="audience_setup").first()
    if audience_setup_step:
        active_audiences_count = OrganizationAudience.objects.filter(
            organization=organization,
            is_archived=False,
            is_active=True,
        ).count()
        if active_audiences_count > 0:
            _set_step_completed(audience_setup_step, user=user, metadata={
                "active_audiences_count": active_audiences_count,
            })
        else:
            _set_step_incomplete(
                audience_setup_step,
                status_value=(
                    OrganizationOnboardingStep.STATUS_ACTIVE
                    if _step_is_actionable(onboarding, "audience_setup")
                    else OrganizationOnboardingStep.STATUS_PENDING
                ),
                blocked_reason=(
                    "At least one active audience is required."
                    if _step_is_actionable(onboarding, "audience_setup")
                    else None
                ),
            )


@transaction.atomic
def initialize_onboarding_for_organization(organization, started_by):
    now = timezone.now()
    if started_by is None:
        primary_membership = OrganizationUsers.objects.filter(
            organization=organization,
            membership_status='active',
            is_active=True,
            is_primary_admin=True
        ).select_related('user').first() or OrganizationUsers.objects.filter(
            organization=organization,
            membership_status='active',
            is_active=True,
        ).select_related('user').first()
        started_by = primary_membership.user if primary_membership else None

    onboarding, created = OrganizationOnboarding.objects.get_or_create(
        organization=organization,
        defaults={
            "status": OrganizationOnboarding.STATUS_IN_PROGRESS,
            "started_by": started_by,
            "started_at": now,
            "metadata": {},
        }
    )

    if onboarding.started_at is None:
        onboarding.started_at = now
    if onboarding.started_by_id is None and started_by is not None:
        onboarding.started_by = started_by
    onboarding.status = OrganizationOnboarding.STATUS_IN_PROGRESS
    onboarding.save(update_fields=["started_at", "started_by", "status", "updated_at"])

    for step_key, order, required in ONBOARDING_STEP_DEFINITIONS:
        OrganizationOnboardingStep.objects.get_or_create(
            onboarding=onboarding,
            organization=organization,
            step_key=step_key,
            defaults={
                "status": OrganizationOnboardingStep.STATUS_PENDING,
                "order": order,
                "required": required,
                "metadata": {},
            }
        )

    _sync_system_managed_steps(onboarding, user=started_by, sync_profile_completion=False)
    return _sync_onboarding_state(onboarding)

def get_onboarding_status(organization):
    onboarding = _get_onboarding_or_initialize(organization)
    _sync_system_managed_steps(onboarding, sync_profile_completion=False)
    return _sync_onboarding_state(onboarding)


def _get_step(onboarding, step_key):
    step = onboarding.steps.filter(step_key=step_key).first()
    if not step:
        raise ValidationError({"step_key": "Onboarding step not found."})
    return step


def _ensure_mutable_step(step_key):
    if step_key in AUTO_COMPLETED_STEP_KEYS:
        raise ValidationError({
            "step_key": f"{step_key} is system-managed and cannot be manually updated."
        })


def mark_step_active(organization, step_key, user, request=None):
    onboarding = _get_onboarding_or_initialize(organization, started_by=user)
    _ensure_mutable_step(step_key)
    step = _get_step(onboarding, step_key)

    if step.status == OrganizationOnboardingStep.STATUS_COMPLETED:
        return onboarding

    step.status = OrganizationOnboardingStep.STATUS_ACTIVE
    step.blocked_reason = None
    step.save(update_fields=["status", "blocked_reason", "updated_at"])

    ActivityLogs.objects.create(
        user=user,
        action=f"Activated onboarding step '{step_key}' for {organization.name}",
        log_type="onboarding",
        timestamp=timezone.now().isoformat(),
    )
    log_tenant_action(
        organization=organization,
        actor_user=user,
        action=f"Activated onboarding step '{step_key}'",
        action_category="onboarding",
        target_entity_type="organization_onboarding_step",
        target_entity_id=step.id,
        target_display=step_key,
        result="success",
        request=request,
        metadata={"step_key": step_key},
    )
    return _sync_onboarding_state(onboarding)


def complete_step(organization, step_key, user, metadata=None, request=None):
    onboarding = _get_onboarding_or_initialize(organization, started_by=user)
    _ensure_mutable_step(step_key)
    step = _get_step(onboarding, step_key)

    if step_key == "launch" and not can_launch_organization(organization):
        raise ValidationError({
            "step_key": "Organization cannot be launched until all required onboarding steps are completed."
        })

    step.status = OrganizationOnboardingStep.STATUS_COMPLETED
    step.completed_by = user
    step.completed_at = timezone.now()
    step.blocked_reason = None
    if metadata:
        step.metadata.update(metadata)
    step.save(update_fields=[
        "status",
        "completed_by",
        "completed_at",
        "blocked_reason",
        "metadata",
        "updated_at",
    ])

    if step_key == "launch":
        onboarding.completed_by = user
        onboarding.completed_at = step.completed_at
        onboarding.save(update_fields=["completed_by", "completed_at", "updated_at"])

    ActivityLogs.objects.create(
        user=user,
        action=f"Completed onboarding step '{step_key}' for {organization.name}",
        log_type="onboarding",
        timestamp=timezone.now().isoformat(),
    )
    log_tenant_action(
        organization=organization,
        actor_user=user,
        action=f"Completed onboarding step '{step_key}'",
        action_category="onboarding",
        target_entity_type="organization_onboarding_step",
        target_entity_id=step.id,
        target_display=step_key,
        result="success",
        request=request,
        before_data={"status": OrganizationOnboardingStep.STATUS_ACTIVE if step_key == "launch" else None},
        after_data={"status": step.status, "metadata": step.metadata},
        metadata={"step_key": step_key},
    )
    return _sync_onboarding_state(onboarding)


def skip_step(organization, step_key, user, reason=None, request=None):
    onboarding = _get_onboarding_or_initialize(organization, started_by=user)
    _ensure_mutable_step(step_key)
    step = _get_step(onboarding, step_key)

    if step.required:
        raise ValidationError({
            "step_key": "Required onboarding steps cannot be skipped."
        })

    step.status = OrganizationOnboardingStep.STATUS_SKIPPED
    step.skipped_by = user
    step.skipped_at = timezone.now()
    if reason:
        step.metadata["skip_reason"] = reason
    step.save(update_fields=[
        "status",
        "skipped_by",
        "skipped_at",
        "metadata",
        "updated_at",
    ])

    ActivityLogs.objects.create(
        user=user,
        action=f"Skipped onboarding step '{step_key}' for {organization.name}",
        log_type="onboarding",
        timestamp=timezone.now().isoformat(),
    )
    log_tenant_action(
        organization=organization,
        actor_user=user,
        action=f"Skipped onboarding step '{step_key}'",
        action_category="onboarding",
        target_entity_type="organization_onboarding_step",
        target_entity_id=step.id,
        target_display=step_key,
        result="success",
        reason=reason,
        request=request,
        after_data={"status": step.status, "metadata": step.metadata},
        metadata={"step_key": step_key},
    )
    return _sync_onboarding_state(onboarding)


def can_launch_organization(organization):
    checklist = get_onboarding_launch_checklist(organization)
    return checklist["can_launch"]


def sync_organization_profile_step(organization, user=None):
    onboarding = _get_onboarding_or_initialize(organization, started_by=user)
    _sync_system_managed_steps(onboarding, user=user, sync_profile_completion=True)
    return _sync_onboarding_state(onboarding)


def get_onboarding_review(organization):
    onboarding = get_onboarding_status(organization)
    steps = list(onboarding.steps.order_by("order"))
    primary_membership = OrganizationUsers.objects.filter(
        organization=organization,
        membership_status="active",
        is_active=True,
        is_primary_admin=True,
    ).select_related("user").first()
    subscription = get_active_subscription(organization)
    subscription_status = (subscription.status or "").lower() if subscription else None

    blocking_issues = []
    for missing_item in get_missing_organization_profile_fields(organization):
        blocking_issues.append({
            "code": missing_item["code"],
            "message": missing_item["message"],
            "step_key": "organization_profile",
        })

    if not primary_membership:
        blocking_issues.append({
            "code": "missing_primary_admin",
            "message": "At least one active primary admin is required.",
            "step_key": "primary_admin",
        })

    if not subscription or not subscription.plan:
        blocking_issues.append({
            "code": "missing_subscription",
            "message": "An active subscription or plan is required before launch.",
            "step_key": "plan_selection",
        })
    elif subscription_status not in WRITE_ALLOWED_SUBSCRIPTION_STATUSES:
        blocking_issues.append({
            "code": "subscription_not_writable",
            "message": f"Subscription status '{subscription_status}' does not currently support launch readiness.",
            "step_key": "plan_selection",
        })

    step_map = {step.step_key: step for step in steps}
    for step_key in ("unit_setup", "audience_setup"):
        step = step_map.get(step_key)
        if step and step.status != OrganizationOnboardingStep.STATUS_COMPLETED:
            blocking_issues.append({
                "code": f"{step_key}_incomplete",
                "message": f"{step_key.replace('_', ' ').title()} is incomplete.",
                "step_key": step_key,
            })

    for step in steps:
        if step.step_key == "launch":
            continue
        if step.required and step.status != OrganizationOnboardingStep.STATUS_COMPLETED:
            blocking_issues.append({
                "code": f"{step.step_key}_required_incomplete",
                "message": f"Required onboarding step '{step.step_key}' is incomplete.",
                "step_key": step.step_key,
            })

    seen_codes = set()
    normalized_issues = []
    for issue in blocking_issues:
        if issue["code"] in seen_codes:
            continue
        seen_codes.add(issue["code"])
        normalized_issues.append(issue)

    return {
        "organization": organization,
        "primary_admin": {
            "user_id": getattr(getattr(primary_membership, "user", None), "user_id", None),
            "email": getattr(getattr(primary_membership, "user", None), "email", None),
            "first_name": getattr(getattr(primary_membership, "user", None), "first_name", None),
            "last_name": getattr(getattr(primary_membership, "user", None), "last_name", None),
            "membership_type": getattr(primary_membership, "membership_type", None),
            "joined_at": getattr(primary_membership, "joined_at", None),
            "accepted_at": getattr(primary_membership, "accepted_at", None),
        },
        "subscription": {
            "plan": getattr(getattr(subscription, "plan", None), "plan", None),
            "status": getattr(subscription, "status", None),
            "trial_ends_at": getattr(subscription, "trial_ends_at", None),
            "next_billing_date": getattr(subscription, "next_billing_date", None),
        },
        "onboarding": onboarding,
        "unit_count": Unit.objects.filter(
            organization=organization,
            is_archived=False,
            is_active=True,
        ).count(),
        "audience_count": OrganizationAudience.objects.filter(
            organization=organization,
            is_archived=False,
            is_active=True,
        ).count(),
        "invited_admin_count": Invitations.objects.filter(
            organization=organization,
            status__in=[Invitations.STATUS_PENDING, Invitations.STATUS_ACCEPTED],
            invited_role__name__in=ONBOARDING_ADMIN_INVITE_ROLE_NAMES,
        ).count(),
        "pending_admin_invite_count": Invitations.objects.filter(
            organization=organization,
            status=Invitations.STATUS_PENDING,
            invited_role__name__in=ONBOARDING_ADMIN_INVITE_ROLE_NAMES,
        ).count(),
        "accepted_admin_invite_count": Invitations.objects.filter(
            organization=organization,
            status=Invitations.STATUS_ACCEPTED,
            invited_role__name__in=ONBOARDING_ADMIN_INVITE_ROLE_NAMES,
        ).count(),
        "revoked_admin_invite_count": Invitations.objects.filter(
            organization=organization,
            status=Invitations.STATUS_REVOKED,
            invited_role__name__in=ONBOARDING_ADMIN_INVITE_ROLE_NAMES,
        ).count(),
        "admin_invites_skipped": bool(
            step_map.get("admin_invites")
            and step_map["admin_invites"].status == OrganizationOnboardingStep.STATUS_SKIPPED
        ),
        "blocking_issues": normalized_issues,
        "can_launch": not normalized_issues,
    }


def get_onboarding_launch_checklist(organization):
    onboarding = get_onboarding_status(organization)
    steps = list(onboarding.steps.order_by("order"))
    step_map = {step.step_key: step for step in steps}
    primary_membership = OrganizationUsers.objects.filter(
        organization=organization,
        membership_status="active",
        is_active=True,
        is_primary_admin=True,
    ).select_related("user").first()
    subscription = get_active_subscription(organization)
    subscription_status = (subscription.status or "").lower() if subscription else "subscription_expired"
    unit_count = Unit.objects.filter(
        organization=organization,
        is_archived=False,
        is_active=True,
    ).count()
    audience_count = OrganizationAudience.objects.filter(
        organization=organization,
        is_archived=False,
        is_active=True,
    ).count()
    active_admin_count = OrganizationUsers.objects.filter(
        organization=organization,
        membership_status="active",
        is_active=True,
        membership_type__in=["owner", "admin"],
    ).count()
    pending_invite_count = Invitations.objects.filter(
        organization=organization,
        status=Invitations.STATUS_PENDING,
        invited_role__name__in=ONBOARDING_ADMIN_INVITE_ROLE_NAMES,
    ).count()

    blocking_issues = []
    warnings = []

    for missing_item in get_missing_organization_profile_fields(organization):
        blocking_issues.append(_build_issue(
            code=missing_item["code"].upper(),
            message=missing_item["message"],
            step_key="organization_profile",
        ))

    if not primary_membership:
        blocking_issues.append(_build_issue(
            code="MISSING_PRIMARY_ADMIN",
            message="Assign an active primary admin before launching.",
            step_key="primary_admin",
        ))

    if unit_count < 1:
        blocking_issues.append(_build_issue(
            code="MISSING_UNIT",
            message="Create at least one unit before launching.",
            step_key="unit_setup",
        ))

    if audience_count < 1:
        blocking_issues.append(_build_issue(
            code="MISSING_AUDIENCE",
            message="Create at least one audience before launching.",
            step_key="audience_setup",
        ))

    if not subscription or not subscription.plan:
        blocking_issues.append(_build_issue(
            code="MISSING_SUBSCRIPTION",
            message="Select an active plan before launching.",
            step_key="plan_selection",
        ))
    elif subscription_status not in WRITE_ALLOWED_SUBSCRIPTION_STATUSES:
        blocking_issues.append(_build_issue(
            code="INVALID_SUBSCRIPTION_STATUS",
            message=f"Subscription status '{subscription_status}' does not allow launch.",
            step_key="plan_selection",
        ))

    module_allowed, module_result = check_module_available(organization, "User Management")
    if not module_allowed:
        blocking_issues.append(_build_issue(
            code=str(module_result.get("code", "MODULE_ACCESS_INVALID")).upper(),
            message=module_result.get("message", "Required module access is invalid."),
            step_key="plan_selection",
        ))

    for step in steps:
        if step.step_key == "launch":
            continue
        if step.step_key in OPTIONAL_ONBOARDING_STEP_KEYS and step.status in {
            OrganizationOnboardingStep.STATUS_COMPLETED,
            OrganizationOnboardingStep.STATUS_SKIPPED,
        }:
            continue
        if step.required and step.status != OrganizationOnboardingStep.STATUS_COMPLETED:
            blocking_issues.append(_build_issue(
                code=f"{step.step_key.upper()}_INCOMPLETE",
                message=f"Complete the {step.step_key.replace('_', ' ')} step before launching.",
                step_key=step.step_key,
            ))

    if pending_invite_count == 0 and active_admin_count <= 1:
        warnings.append(_build_issue(
            code="NO_EXTRA_ADMINS",
            message="You have not invited any additional admins.",
            step_key="admin_invites",
            severity="warning",
        ))

    seen = set()
    normalized_blocking = []
    for issue in blocking_issues:
        key = (issue["code"], issue["step_key"])
        if key in seen:
            continue
        seen.add(key)
        normalized_blocking.append(issue)

    launch_step = step_map.get("launch")
    launch_status = launch_step.status if launch_step else OrganizationOnboardingStep.STATUS_PENDING

    return {
        "organization_id": organization.organization_id,
        "organization_name": organization.name,
        "organization_profile": {"status": step_map["organization_profile"].status},
        "primary_admin": {"status": step_map["primary_admin"].status},
        "plan_selection": {"status": step_map["plan_selection"].status},
        "review_details": {"status": step_map["review_details"].status},
        "unit_setup": {"status": step_map["unit_setup"].status},
        "admin_invites": {
            "status": step_map["admin_invites"].status,
            "skipped": step_map["admin_invites"].status == OrganizationOnboardingStep.STATUS_SKIPPED,
        },
        "audience_setup": {"status": step_map["audience_setup"].status},
        "launch": {"status": launch_status},
        "blocking_issues": normalized_blocking,
        "warnings": warnings,
        "can_launch": not normalized_blocking,
        "subscription_status": subscription_status,
        "plan_name": getattr(getattr(subscription, "plan", None), "plan", None),
        "unit_count": unit_count,
        "audience_count": audience_count,
        "active_admin_count": active_admin_count,
        "pending_invite_count": pending_invite_count,
        "onboarding_status": onboarding.status,
        "launch_completed_at": getattr(launch_step, "completed_at", None),
        "onboarding_completed_at": onboarding.completed_at,
    }


def launch_organization(organization, user, request=None):
    checklist = get_onboarding_launch_checklist(organization)
    onboarding = get_onboarding_status(organization)
    launch_step = onboarding.steps.get(step_key="launch")

    if launch_step.status == OrganizationOnboardingStep.STATUS_COMPLETED:
        return {
            "message": "Organization has already been launched.",
            "already_launched": True,
            "launch_summary": get_onboarding_launch_checklist(organization),
        }, False

    if checklist["blocking_issues"]:
        raise ValidationError({
            "error": "Organization cannot be launched until all required onboarding conditions are met.",
            "blocking_issues": checklist["blocking_issues"],
        })

    onboarding = complete_step(
        organization,
        "launch",
        user,
        metadata={"warnings": checklist["warnings"]},
        request=request,
    )
    subscription = get_active_subscription(organization)
    subscription_status = (subscription.status or "").lower() if subscription else None
    if organization.status != "active" and subscription_status == "active":
        organization.status = "active"
        organization.save(update_fields=["status", "updated_at"])

    launch_summary = get_onboarding_launch_checklist(organization)
    log_tenant_action(
        organization=organization,
        actor_user=user,
        action=f"Launched organization '{organization.name}'",
        action_category="onboarding",
        target_entity_type="organization_onboarding",
        target_entity_id=organization.organization_id,
        target_display=organization.name,
        result="success",
        request=request,
        after_data={
            "onboarding_status": onboarding.status,
            "launch_status": launch_summary["launch"]["status"],
            "organization_status": organization.status,
        },
        metadata={
            "warnings": checklist["warnings"],
            "plan_name": launch_summary["plan_name"],
            "subscription_status": launch_summary["subscription_status"],
        },
    )
    return {
        "message": "Organization launched successfully.",
        "already_launched": False,
        "launch_summary": launch_summary,
        "completed_by": getattr(user, "email", None),
        "completed_at": onboarding.completed_at,
    }, True


def sync_unit_setup_step(organization, user=None):
    onboarding = _get_onboarding_or_initialize(organization, started_by=user)
    _sync_system_managed_steps(onboarding, user=user, sync_profile_completion=False)
    return _sync_onboarding_state(onboarding)


def sync_admin_invites_step(organization, user=None):
    onboarding = _get_onboarding_or_initialize(organization, started_by=user)
    _sync_system_managed_steps(onboarding, user=user, sync_profile_completion=False)
    return _sync_onboarding_state(onboarding)


def sync_audience_setup_step(organization, user=None):
    onboarding = _get_onboarding_or_initialize(organization, started_by=user)
    _sync_system_managed_steps(onboarding, user=user, sync_profile_completion=False)
    return _sync_onboarding_state(onboarding)
