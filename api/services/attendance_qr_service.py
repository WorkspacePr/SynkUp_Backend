import hashlib
import uuid
from datetime import timedelta

import jwt
from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from api.models import AttendanceQRToken, AttendanceRecord, AttendanceRejectionEvent, AttendanceSession, AudienceMember, OrganizationUsers
from api.services.session_service import SessionAPIError, emit, require_subscription_write
from api.services.audit_service import log_tenant_action
from api.services.plan_enforcement_service import enforce_plan_limit_or_raise


ISSUER = 'synkup-backend'
TOKEN_TYPE = 'synkup-attendance-qr'
AUDIENCE = 'synkup-attendance'


def _key():
    key = getattr(settings, 'QR_SIGNING_KEY', '')
    if len(key.encode()) < 32: raise SessionAPIError('QR_CONFIGURATION_ERROR', 'QR signing is not securely configured.', 503)
    return key


@transaction.atomic
def issue_qr(session):
    session = AttendanceSession.objects.select_for_update().get(pk=session.pk)
    require_subscription_write(session.organization, 'QR generation')
    if session.status != session.LIVE: raise SessionAPIError('SESSION_NOT_LIVE', 'QR is available only for a live session.', 409)
    now = timezone.now(); skew = getattr(settings, 'QR_CLOCK_SKEW_SECONDS', 3)
    if not session.scheduled_start_at <= now < session.scheduled_end_at:
        raise SessionAPIError("OUTSIDE_SESSION_WINDOW", "QR is available only during the session window.", 409)
    current = session.qr_tokens.order_by('-generation').first()
    if current and current.expires_at != session.scheduled_end_at and current.expires_at <= now + timedelta(seconds=skew):
        current = None
    if not current:
        generation = (session.qr_tokens.order_by('-generation').values_list('generation', flat=True).first() or 0) + 1
        current = AttendanceQRToken.objects.create(
            organization=session.organization, unit=session.unit, audience=session.audience,
            session=session, generation=generation, issued_at=now,
            expires_at=min(session.scheduled_end_at, now + timedelta(seconds=session.qr_refresh_interval_seconds)),
        )
        emit(session, 'qr.rotated', {'generation': generation, 'expires_at': current.expires_at.isoformat()})
    payload = {'jti': str(current.token_id), 'typ': TOKEN_TYPE, 'iss': ISSUER, 'aud': AUDIENCE, 'iat': int(current.issued_at.timestamp()), 'exp': int(current.expires_at.timestamp()), 'tenant_id': str(session.organization_id), 'unit_id': str(session.unit_id), 'audience_id': str(session.audience_id), 'session_id': str(session.session_id), 'generation': current.generation}
    token = jwt.encode(payload, _key(), algorithm='HS256', headers={'typ':'JWT'})
    return {
        'session_id': str(session.session_id),
        'session_code': str(session.session_id),
        'token': token,
        'issued_at': current.issued_at,
        'expires_at': current.expires_at,
        'refresh_interval_seconds': session.qr_refresh_interval_seconds,
        'qr_refresh_interval_seconds': session.qr_refresh_interval_seconds,
    }


def decode_qr(token):
    try:
        payload = jwt.decode(token, _key(), algorithms=['HS256'], issuer=ISSUER, audience=AUDIENCE, leeway=getattr(settings, 'QR_CLOCK_SKEW_SECONDS', 3), options={'require':['exp','iat','jti','iss','aud','typ']})
    except jwt.ExpiredSignatureError: raise SessionAPIError('QR_EXPIRED', 'The QR code has expired.', 409)
    except jwt.PyJWTError: raise SessionAPIError('QR_INVALID', 'The QR code is invalid.', 400)
    if payload.get('typ') != TOKEN_TYPE: raise SessionAPIError('QR_INVALID', 'The QR code is invalid.', 400)
    try:
        for field in ('session_id', 'jti'):
            uuid.UUID(payload[field])
        for field in ('tenant_id', 'unit_id', 'audience_id', 'generation'):
            if int(payload[field]) <= 0:
                raise ValueError
        if not isinstance(payload['iat'], int) or not isinstance(payload['exp'], int) or payload['exp'] <= payload['iat']:
            raise ValueError
    except (KeyError, ValueError, TypeError, AttributeError):
        raise SessionAPIError('QR_INVALID', 'The QR code is invalid.', 400)
    return payload


def fingerprint(token): return hashlib.sha256((token or '').encode()).hexdigest()[:32]


@transaction.atomic
def check_in(request, token):
    # Check-in is an operational write, including through the mobile API.
    enforce_plan_limit_or_raise(request.organization, 'scan_attendance_record', user=request.user, request=request)
    payload = decode_qr(token)
    if str(request.organization.organization_id) != str(payload.get('tenant_id')): raise SessionAPIError('QR_INVALID', 'The QR code is invalid.', 400)
    try: session = AttendanceSession.objects.select_for_update().select_related('audience','unit').get(pk=payload['session_id'], organization=request.organization)
    except (AttendanceSession.DoesNotExist, KeyError, ValueError): raise SessionAPIError('QR_INVALID', 'The QR code is invalid.', 400)
    now = timezone.now()
    if session.actual_ended_at or session.status not in {session.LIVE, session.SCHEDULED} or now >= session.scheduled_end_at:
        raise SessionAPIError('SESSION_NOT_LIVE', 'This session is not accepting attendance.', 409)
    if session.status == session.SCHEDULED or now < session.scheduled_start_at:
        raise SessionAPIError('SESSION_NOT_STARTED', 'This session has not started accepting attendance.', 409)
    if any(str(actual) != str(payload.get(key)) for actual, key in ((session.unit_id,'unit_id'),(session.audience_id,'audience_id'))): raise SessionAPIError('QR_INVALID', 'The QR code is invalid.', 400)
    qr = AttendanceQRToken.objects.filter(token_id=payload.get('jti'), session=session, generation=payload.get('generation')).first()
    if not qr: raise SessionAPIError('QR_INVALID', 'The QR code is invalid.', 400)
    if any(str(actual) != str(payload.get(key)) for actual, key in (
        (qr.organization_id, 'tenant_id'), (qr.unit_id, 'unit_id'), (qr.audience_id, 'audience_id'),
        (int(qr.issued_at.timestamp()), 'iat'), (int(qr.expires_at.timestamp()), 'exp'))):
        raise SessionAPIError('QR_INVALID', 'The QR code is invalid.', 400)
    if session.qr_tokens.filter(generation__gt=qr.generation).exists():
        raise SessionAPIError('QR_INVALID', 'The QR code is no longer valid. Scan the current code.', 400)
    membership = OrganizationUsers.objects.filter(organization=request.organization, user=request.user, is_active=True, membership_status='active', access_status='active').first()
    if not getattr(request.user, 'is_active', False) or not membership: raise SessionAPIError('USER_INACTIVE', 'The user cannot check in.', 403)
    if not AudienceMember.objects.filter(audience=session.audience, user=request.user, is_active=True).exists(): raise SessionAPIError('USER_NOT_ELIGIBLE', 'The user is not eligible for this attendance window.', 403)
    if not session.audience.is_active or session.audience.is_archived:
        raise SessionAPIError('USER_NOT_ELIGIBLE', 'This audience is no longer accepting attendance.', 403)
    now = timezone.now()
    if now < session.scheduled_start_at or now >= session.scheduled_end_at: raise SessionAPIError('OUTSIDE_ATTENDANCE_WINDOW', 'Attendance is outside the allowed window.', 409)
    status = AttendanceRecord.PRESENT if now <= session.scheduled_start_at + timedelta(minutes=session.late_allowance_minutes) else AttendanceRecord.LATE
    if AttendanceRecord.objects.filter(session=session, user=request.user).exists():
        raise SessionAPIError('ATTENDANCE_ALREADY_RECORDED', 'Attendance was already recorded.', 409)
    enforce_plan_limit_or_raise(request.organization,'create_attendance_record',user=request.user,request=request)
    require_subscription_write(request.organization, 'attendance recording')
    try:
        with transaction.atomic():
            record = AttendanceRecord.objects.create(organization=session.organization, unit=session.unit, audience=session.audience, session=session, user=request.user, recorded_at_server=now, status=status, original_status=status, qr_token_id=qr.token_id)
    except IntegrityError: raise SessionAPIError('ATTENDANCE_ALREADY_RECORDED', 'Attendance was already recorded.', 409)
    emit(session, 'attendance.accepted', {'record_id':str(record.record_id),'status':status,'recorded_at':now.isoformat()})
    return record


def record_rejection(request, code, token='', session=None):
    AttendanceRejectionEvent.objects.create(organization=request.organization, session=session, user=request.user if request.user.is_authenticated else None, code=code, token_fingerprint=fingerprint(token))
    log_tenant_action(organization=request.organization,actor_user=request.user if request.user.is_authenticated else None,action='attendance.rejected',action_category='attendance_security',target_entity_type='attendance_session',target_entity_id=getattr(session,'session_id',None),unit=getattr(session,'unit',None),audience=getattr(session,'audience',None),result='denied',reason=code,request=request,metadata={'token_fingerprint':fingerprint(token)})
