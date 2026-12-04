"""Member projections over the shared session and attendance domain."""
import hashlib
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from api.models import AttendanceRecord, AttendanceSession, AudienceMember, OrganizationUsers
from api.models.member_models import MemberScanRequest
from api.services.attendance_qr_service import check_in, decode_qr, record_rejection
from api.services.session_service import SessionAPIError


def iso(value):
    return value.astimezone(ZoneInfo('UTC')).isoformat().replace('+00:00', 'Z') if value else None


def org_timezone(org):
    try:
        return ZoneInfo(org.timezone or 'UTC')
    except (ValueError, ZoneInfoNotFoundError):
        return ZoneInfo('UTC')


def state(session, now):
    if session.status == session.CANCELLED:
        return 'cancelled'
    if session.actual_ended_at or session.status in {session.COMPLETED, session.LOCKED, session.ARCHIVED} or now >= session.scheduled_end_at:
        return 'ended'
    if session.status == session.LIVE and now >= session.scheduled_start_at:
        return 'active'
    return 'upcoming'


def manager(session):
    user = session.created_by
    return ' '.join(filter(None, [user.first_name, user.last_name])).strip() or user.username or 'Session manager'


def record_dto(record):
    return dict(id=str(record.pk), sessionId=str(record.session_id), sessionName=record.session.name,
                audience=record.audience.name, confirmedAt=None if (record.corrected_status or record.status) == 'ABSENT' else iso(record.recorded_at_server),
                status=(record.corrected_status or record.status).title(), manager=manager(record.session), organisation=record.organization.name)


def session_dto(session, now, records):
    own_record = records.get(session.pk)
    current = state(session, now)
    return dict(id=str(session.pk), name=session.name, audience=session.audience.name,
                manager=manager(session), startsAt=iso(session.scheduled_start_at), endsAt=iso(session.scheduled_end_at),
                state=current, display_status=session.display_status(now), canMarkAttendance=current == 'active' and own_record is None and session.audience.is_active and not session.audience.is_archived,
                attendanceRecordId=str(own_record) if own_record else None)


def personal_records(request):
    from django.db.models.functions import Coalesce
    return AttendanceRecord.objects.filter(organization=request.organization, user=request.user).annotate(
        member_status=Coalesce('corrected_status', 'status')).select_related('session__created_by', 'audience', 'organization')


def assigned_sessions(request):
    from django.db.models.functions import Coalesce
    eligible = AudienceMember.objects.filter(audience_id=OuterRef('audience_id'), user=request.user, is_active=True,
        joined_at__lte=Coalesce(OuterRef('actual_ended_at'), OuterRef('scheduled_end_at')))
    historical = AttendanceRecord.objects.filter(session_id=OuterRef('pk'), user=request.user, organization=request.organization)
    return AttendanceSession.objects.filter(organization=request.organization).exclude(status='DRAFT').annotate(
        member_eligible=Exists(eligible), own_history=Exists(historical)
    ).filter(Q(member_eligible=True) | Q(own_history=True)).select_related('audience', 'created_by')


def date_filter(qs, params, org, field):
    dates = {}
    for key in ('date_from', 'date_to'):
        raw = params.get(key)
        if raw is not None:
            try:
                parsed = datetime.strptime(raw, '%Y-%m-%d').date()
                if parsed.isoformat() != raw:
                    raise ValueError
                dates[key] = parsed
            except (ValueError, TypeError):
                raise ValidationError({key: 'Use YYYY-MM-DD.'})
    if len(dates) == 2 and dates['date_from'] > dates['date_to']:
        raise ValidationError({'date_to': 'Must not precede date_from.'})
    tz = org_timezone(org)
    if 'date_from' in dates:
        qs = qs.filter(**{field + '__gte': datetime.combine(dates['date_from'], time.min, tz)})
    if 'date_to' in dates:
        try:
            end = dates['date_to'] + timedelta(days=1)
        except OverflowError:
            raise ValidationError({'date_to': 'Date is out of range.'})
        qs = qs.filter(**{field + '__lt': datetime.combine(end, time.min, tz)})
    return qs


def active_audience_members(organization, *, joined_by=None):
    """Actual audience membership, backed by active tenant membership; roles grant no eligibility."""
    memberships = OrganizationUsers.objects.filter(
        organization=organization, is_active=True, membership_status='active',
        access_status='active', user__is_active=True,
    )
    members = AudienceMember.objects.filter(audience__organization=organization, is_active=True)
    if joined_by is not None:
        members = members.filter(joined_at__lte=joined_by)
        memberships = memberships.filter(Q(joined_at__isnull=True) | Q(joined_at__lte=joined_by))
    return members.filter(user_id__in=memberships.values('user_id'))


@transaction.atomic
def finalize_session(session_id, now=None):
    """Only finalise ended, non-cancelled sessions; never backfill pre-join absence."""
    now = now or timezone.now()
    session = AttendanceSession.objects.select_for_update().get(pk=session_id)
    if session.attendance_finalized_at or session.status in {session.DRAFT, session.SCHEDULED, session.EXPIRED, session.CANCELLED} or state(session, now) != 'ended':
        return
    if (session.actual_ended_at or session.scheduled_end_at) <= session.scheduled_start_at:
        AttendanceSession.objects.filter(pk=session.pk).update(attendance_finalized_at=now)
        return
    eligible = active_audience_members(
        session.organization, joined_by=session.scheduled_start_at,
    ).filter(audience=session.audience)
    existing = session.records.values('user_id')
    AttendanceRecord.objects.bulk_create([
        AttendanceRecord(organization_id=session.organization_id, unit_id=session.unit_id,
                         audience_id=session.audience_id, session=session, user_id=user_id,
                         status='ABSENT', original_status='ABSENT', recorded_at_server=None,
                         creation_source='FINALISATION', validation_result='SESSION_FINALISED')
        for user_id in eligible.exclude(user_id__in=existing).values_list('user_id', flat=True)
    ], ignore_conflicts=True)
    AttendanceSession.objects.filter(pk=session.pk).update(attendance_finalized_at=now)


def finalize_personal(request):
    now = timezone.now()
    ids = assigned_sessions(request).filter(attendance_finalized_at__isnull=True,
        status__in=['LIVE', 'COMPLETED', 'LOCKED', 'ARCHIVED']).filter(
        Q(scheduled_end_at__lte=now) | Q(actual_ended_at__isnull=False) | Q(status__in=['COMPLETED', 'LOCKED', 'ARCHIVED'])
    ).values_list('pk', flat=True)
    for session_id in ids:
        finalize_session(session_id, now)


def failure(code, message, status):
    return {'status': code, 'code': code, 'message': message}, status


@transaction.atomic
def scan(request, payload, key):
    # Serialise all scans for this membership; session locking in check_in also
    # serialises writes against administrative lifecycle transitions.
    membership = OrganizationUsers.objects.select_for_update().get(pk=request.member_membership.pk)
    if not membership.is_active or membership.membership_status != 'active' or membership.access_status != 'active':
        raise SessionAPIError('MEMBERSHIP_RESTRICTED', 'Active membership is required.', 403)
    if membership.organization.status not in {'active', 'trial'}:
        raise SessionAPIError('ORGANIZATION_RESTRICTED', 'Organisation access is restricted.', 403)
    digest = hashlib.sha256(payload.encode()).hexdigest()
    previous = MemberScanRequest.objects.filter(membership=request.member_membership, key=key).first()
    if previous:
        if previous.fingerprint != digest:
            return failure('idempotency_conflict', 'This request key was used for a different QR code.', 409)
        return previous.response, previous.status_code
    try:
        claims = decode_qr(payload)
        if str(claims.get('tenant_id')) != str(request.organization.pk):
            raise SessionAPIError('MEMBER_WRONG_ORG', 'The QR code does not match your organisation.', 403)
        # Nested savepoint keeps the outer idempotency transaction usable on
        # domain errors and uniqueness violations.
        with transaction.atomic():
            record = check_in(request, payload)
        record = personal_records(request).get(pk=record.pk)
        result, status_code = {'status': 'success', 'record': record_dto(record), 'server_time': iso(timezone.now())}, 201
    except SessionAPIError as exc:
        code = str(exc.detail['code'])
        mapping = {'QR_EXPIRED': ('expired', 400), 'QR_INVALID': ('invalid_qr', 400),
                   'MEMBER_WRONG_ORG': ('wrong_org', 403), 'USER_NOT_ELIGIBLE': ('ineligible', 403),
                   'SESSION_NOT_STARTED': ('not_started', 409), 'SESSION_NOT_LIVE': ('closed', 409),
                   'OUTSIDE_ATTENDANCE_WINDOW': ('closed', 409), 'QR_CONFIGURATION_ERROR': ('server_error', 503)}
        if code == 'ATTENDANCE_ALREADY_RECORDED':
            existing = personal_records(request).filter(session_id=claims['session_id']).first()
            result, status_code = dict(status='duplicate', code='duplicate', message='Attendance has already been recorded.', existingRecordId=str(existing.pk)), 409
        elif code in mapping:
            mobile_code, status_code = mapping[code]
            result, status_code = failure(mobile_code, str(exc.detail['message']), status_code)
        else:
            raise
    if status_code < 500:
        if status_code != 201:
            record_rejection(request, code, payload)
        MemberScanRequest.objects.create(membership=request.member_membership, key=key,
            fingerprint=digest, response=result, status_code=status_code)
    return result, status_code
