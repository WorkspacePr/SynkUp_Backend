from copy import deepcopy

from api.models import PlatformAuditLog, PlatformUserRole


SENSITIVE_KEYS = {
    "password",
    "password_confirm",
    "token",
    "reset_token",
    "secret_key",
    "code",
    "code_hash",
    "access",
    "refresh",
}

PLATFORM_ROLE_RANK = {
    "Developer": 10,
    "Support Engineer": 20,
    "Operations": 30,
    "System Admin": 40,
}


def mask_sensitive_data(data):
    if data is None:
        return {}
    if isinstance(data, dict):
        masked = {}
        for key, value in data.items():
            if str(key).lower() in SENSITIVE_KEYS:
                masked[key] = "***"
            else:
                masked[key] = mask_sensitive_data(value)
        return masked
    if isinstance(data, list):
        return [mask_sensitive_data(item) for item in data]
    return data


def get_client_ip(request):
    if not request:
        return None
    xff = request.META.get("HTTP_X_FORWARDED_FOR")
    if xff:
        return xff.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


def get_user_agent(request):
    if not request:
        return None
    return request.META.get("HTTP_USER_AGENT", "")[:512] or None


def resolve_actor_platform_role(user):
    if not user or not getattr(user, "is_authenticated", False):
        return None
    if getattr(user, "is_superuser", False):
        return "System Admin"

    highest_role = None
    highest_rank = -1
    assignments = PlatformUserRole.objects.filter(user=user).select_related("role")
    for assignment in assignments:
        rank = PLATFORM_ROLE_RANK.get(assignment.role.name, 0)
        if rank > highest_rank:
            highest_rank = rank
            highest_role = assignment.role.name
    return highest_role


def create_platform_audit_log(
    *,
    action,
    action_category,
    target_entity_type,
    actor_user=None,
    actor_platform_role=None,
    target_entity_id=None,
    target_display=None,
    organization=None,
    result=PlatformAuditLog.RESULT_SUCCESS,
    reason=None,
    before_data=None,
    after_data=None,
    metadata=None,
    ip_address=None,
    user_agent=None,
):
    if actor_platform_role is None and actor_user is not None:
        actor_platform_role = resolve_actor_platform_role(actor_user)

    return PlatformAuditLog.objects.create(
        actor_user=actor_user,
        actor_platform_role=actor_platform_role,
        action=action,
        action_category=action_category,
        target_entity_type=target_entity_type,
        target_entity_id=str(target_entity_id) if target_entity_id is not None else None,
        target_display=target_display,
        organization=organization,
        result=result,
        reason=reason,
        before_data=mask_sensitive_data(deepcopy(before_data or {})),
        after_data=mask_sensitive_data(deepcopy(after_data or {})),
        metadata=mask_sensitive_data(deepcopy(metadata or {})),
        ip_address=ip_address,
        user_agent=user_agent,
    )


def log_platform_action(
    *,
    action,
    action_category,
    target_entity_type,
    actor_user=None,
    request=None,
    actor_platform_role=None,
    target_entity_id=None,
    target_display=None,
    organization=None,
    result=PlatformAuditLog.RESULT_SUCCESS,
    reason=None,
    before_data=None,
    after_data=None,
    metadata=None,
):
    return create_platform_audit_log(
        actor_user=actor_user,
        actor_platform_role=actor_platform_role,
        action=action,
        action_category=action_category,
        target_entity_type=target_entity_type,
        target_entity_id=target_entity_id,
        target_display=target_display,
        organization=organization,
        result=result,
        reason=reason,
        before_data=before_data,
        after_data=after_data,
        metadata=metadata,
        ip_address=get_client_ip(request),
        user_agent=get_user_agent(request),
    )
