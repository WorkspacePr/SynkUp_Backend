from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import APIException

from api.models import AttendanceSession, OrganizationAudience, OrganizationUserRole, SessionRealtimeEvent
from api.permissions import TENANT_AUDIENCE_ADMIN, TENANT_SUPER_ADMIN, TENANT_UNIT_ADMIN
from api.services.audit_service import log_tenant_action
from api.services.plan_enforcement_service import _effective_subscription_status, get_active_subscription
from api.services.plan_enforcement_service import enforce_plan_limit_or_raise


class SessionAPIError(APIException):
    status_code = 400
    def __init__(self, code, message, status_code=400, extra=None):
        self.status_code = status_code
        detail = {'code': code, 'message': message}
        if extra: detail.update(extra)
        super().__init__(detail)


def close_elapsed_sessions(queryset, now=None):
    from api.services.member_service import finalize_session

    now = now or timezone.now()
    due = queryset.filter(status__in=['SCHEDULED', 'LIVE'], scheduled_end_at__lte=now)
    for session_id in due.order_by('pk').values_list('pk', flat=True):
        with transaction.atomic():
            session = due.select_for_update().filter(pk=session_id).first()
            if session is None:
                continue
            session.version += 1
            if session.status == session.LIVE:
                session.status = session.COMPLETED
                session.actual_ended_at = session.scheduled_end_at
            else:
                session.status = session.EXPIRED
            session.save(update_fields=['status', 'actual_ended_at', 'version', 'updated_at'])
            if session.status == session.COMPLETED:
                finalize_session(session.pk, now)
            emit(session, 'session.' + session.status.lower(), {'version': session.version})


def actor_scope(request):
    assignments = list(getattr(request, 'organization_roles', []) or [])
    roles = {a.role.name for a in assignments}
    return {
        'roles': roles,
        'super': TENANT_SUPER_ADMIN in roles and any(a.role.name == TENANT_SUPER_ADMIN and not a.unit_id and not a.audience_id for a in assignments),
        'units': {a.unit_id for a in assignments if a.role.name == TENANT_UNIT_ADMIN and a.unit_id},
        'audiences': {a.audience_id for a in assignments if a.role.name == TENANT_AUDIENCE_ADMIN and a.audience_id},
    }


def scoped_sessions(request):
    qs = AttendanceSession.objects.filter(organization=request.organization).select_related('unit', 'audience', 'created_by')
    scope = actor_scope(request)
    if scope['super']: return qs
    filters = Q()
    if scope['units']: filters |= Q(unit_id__in=scope['units'])
    if scope['audiences']: filters |= Q(audience_id__in=scope['audiences'])
    return qs.filter(filters) if filters else qs.none()


def require_audience_operator(request, audience):
    scope = actor_scope(request)
    if not (scope['super'] or audience.unit_id in scope['units'] or audience.audience_id in scope['audiences']):
        raise SessionAPIError('SESSION_PERMISSION_DENIED', 'This action is not permitted for the requested session.', 403)


def require_subscription_write(organization, action):
    status = _effective_subscription_status(get_active_subscription(organization))
    # MVP policy: grace is read-only for new sessions, activation, QR and check-in.
    if status not in {'active', 'trial'}:
        raise SessionAPIError('SUBSCRIPTION_RESTRICTED', f'Subscription state does not permit {action}.', 403)


def require_version(session, supplied):
    try: supplied = int(supplied)
    except (TypeError, ValueError): supplied = None
    if supplied != session.version:
        raise SessionAPIError('SESSION_VERSION_CONFLICT', 'The session has changed. Refresh and retry.', 409, {'current_version': session.version})


def ensure_transition(session, target, request=None):
    if not session.can_transition_to(target):
        code = 'SESSION_ARCHIVED' if session.status == AttendanceSession.ARCHIVED else 'SESSION_LOCKED' if session.status == AttendanceSession.LOCKED else 'SESSION_INVALID_STATE'
        extra = None
        if request is not None:
            extra = {
                'current_session': {
                    'id': str(session.session_id),
                    'status': session.status,
                    'version': session.version,
                    'actions': available_actions(request, session),
                }
            }
        raise SessionAPIError(code, f'{session.status} cannot transition to {target}.', 409, extra)


def lock_audience(audience_id):
    return OrganizationAudience.objects.select_for_update().get(audience_id=audience_id)


def ensure_no_overlap(session, start=None, end=None):
    start, end = start or session.scheduled_start_at, end or session.scheduled_end_at
    conflict = AttendanceSession.objects.select_for_update().filter(
        organization=session.organization, audience=session.audience,
        status__in=[AttendanceSession.SCHEDULED, AttendanceSession.LIVE],
        scheduled_start_at__lt=end, scheduled_end_at__gt=start,
    ).exclude(pk=session.pk).exists()
    if conflict: raise SessionAPIError('SESSION_OVERLAP', 'This session overlaps another scheduled or live session.', 409)


def available_actions(request, session):
    scope = actor_scope(request)
    operate = scope['super'] or session.unit_id in scope['units'] or session.audience_id in scope['audiences']
    return {
        'edit': operate and session.status in {session.DRAFT, session.SCHEDULED},
        'schedule': operate and session.status == session.DRAFT,
        'start': operate and session.display_status(timezone.now()) == 'ready_to_start',
        'extend': operate and session.status in {session.SCHEDULED, session.LIVE},
        'adjust_late_allowance': operate and session.status in {session.SCHEDULED, session.LIVE},
        'complete': operate and session.status == session.LIVE,
        'lock': operate and session.status == session.COMPLETED,
        'archive': operate and session.status in {session.COMPLETED, session.LOCKED},
        'cancel': operate and session.status in {session.DRAFT, session.SCHEDULED},
        'view_attendance': operate or scope['super'] or session.unit_id in scope['units'],
    }


def emit(session, event_type, payload=None):
    return SessionRealtimeEvent.objects.create(organization=session.organization, session=session, event_type=event_type, payload=payload or {})


def audit(request, session, action, before=None, after=None, reason=None):
    log_tenant_action(organization=session.organization, actor_user=request.user, action=action, action_category='attendance_session', target_entity_type='attendance_session', target_entity_id=session.session_id, target_display=session.name, unit=session.unit, audience=session.audience, reason=reason, before_data=before, after_data=after, request=request, metadata={'correlation_id': request.headers.get('X-Correlation-ID')})


@transaction.atomic
def transition(request, session_id, target, version, reason=None):
    try:
        session = AttendanceSession.objects.select_for_update().select_related('audience', 'unit', 'organization').get(pk=session_id, organization=request.organization)
    except (AttendanceSession.DoesNotExist, ValueError, TypeError):
        raise SessionAPIError('SESSION_NOT_FOUND', 'Session not found.', 404)
    require_audience_operator(request, session.audience)
    require_version(session, version)
    ensure_transition(session, target, request)
    before = {'status': session.status, 'version': session.version}
    now = timezone.now()
    if target == session.SCHEDULED:
        require_subscription_write(session.organization, 'session scheduling')
        if session.scheduled_end_at <= session.scheduled_start_at:
            raise SessionAPIError('INVALID_SESSION_TIME', 'Session end time must be after its start time.', 400)
        if session.scheduled_date != session.scheduled_start_at.date():
            raise SessionAPIError('INVALID_SESSION_TIME', 'Scheduled date must match the session start time.', 400)
        if not session.audience.is_active or session.audience.is_archived:
            raise SessionAPIError('AUDIENCE_INACTIVE', 'The audience is inactive.', 409)
        lock_audience(session.audience_id); ensure_no_overlap(session)
    elif target == session.LIVE:
        enforce_plan_limit_or_raise(session.organization,'create_attendance_session',user=request.user,request=request,metadata={'session_id':str(session.session_id)})
        require_subscription_write(session.organization, 'session activation')
        if not session.audience.is_active or session.audience.is_archived: raise SessionAPIError('AUDIENCE_INACTIVE', 'The audience is inactive.', 409)
        lock_audience(session.audience_id); ensure_no_overlap(session)
        now = timezone.now()
        if not session.scheduled_start_at <= now < session.scheduled_end_at:
            raise SessionAPIError('OUTSIDE_SESSION_WINDOW', 'Start the session during its scheduled window.', 409)
        session.actual_started_at = now
    elif target == session.COMPLETED: session.actual_ended_at = min(now, session.scheduled_end_at)
    elif target == session.LOCKED: session.locked_at = now
    elif target == session.ARCHIVED: session.is_archived = True
    elif target == session.CANCELLED:
        if not (reason or '').strip(): raise SessionAPIError('VALIDATION_ERROR', 'A cancellation reason is required.', 400)
        session.cancellation_reason = reason.strip()
    session.status = target; session.version += 1; session.save()
    if target in {session.COMPLETED, session.LOCKED, session.ARCHIVED}:
        from api.services.member_service import finalize_session
        finalize_session(session.pk, now)
    event = {'SCHEDULED':'session.scheduled','LIVE':'session.started','COMPLETED':'session.completed','LOCKED':'session.locked','ARCHIVED':'session.archived','CANCELLED':'session.cancelled'}[target]
    emit(session, event, {'version': session.version})
    audit(request, session, event, before, {'status': session.status, 'version': session.version}, reason)
    return session
