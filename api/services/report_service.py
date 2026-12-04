"""Report request, authorization, CSV generation, and private download helpers."""
import csv
import hashlib
import io
import logging
from datetime import timedelta

from django.core.files.base import ContentFile
from django.core import signing
from django.db import transaction
from django.db.models import Count, Q
from django.db.models.functions import Coalesce
from django.urls import reverse
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from api.models import (AudienceMember, AttendanceRecord, AttendanceSession,
                        OrganizationAudience, OrganizationUsers, ReportGenerationJob,
                        Reports, Unit)
from api.permissions import (TENANT_AUDIENCE_ADMIN, TENANT_SUPER_ADMIN, TENANT_UNIT_ADMIN,
                             get_user_organization_role_assignments, user_has_organization_role)
from api.services.audit_service import log_tenant_action
from api.services.report_storage import get_report_storage

logger = logging.getLogger(__name__)
MAX_REPORT_RANGE_DAYS = 366
DOWNLOAD_TTL = timedelta(hours=24)
SAFE_FAILURE_MESSAGE = "We couldn't generate this report. Please try again."


def _allowed_scope(user, organization, scope, unit=None, audience=None):
    if user_has_organization_role(user, organization, {TENANT_SUPER_ADMIN}):
        return True
    assignments = get_user_organization_role_assignments(user, organization)
    if scope == 'unit' and unit:
        return assignments.filter(role__name=TENANT_UNIT_ADMIN, unit=unit).exists()
    if scope == 'audience' and audience:
        return assignments.filter(role__name=TENANT_AUDIENCE_ADMIN, audience=audience).exists() or assignments.filter(role__name=TENANT_UNIT_ADMIN, unit=audience.unit).exists()
    return False


def resolve_scope(*, user, organization, scope, unit_id=None, audience_id=None):
    unit = Unit.objects.filter(unit_id=unit_id, organization=organization, is_archived=False).first() if unit_id else None
    audience = OrganizationAudience.objects.select_related('unit').filter(audience_id=audience_id, organization=organization, is_active=True).first() if audience_id else None
    if scope == 'organization':
        if unit_id or audience_id:
            raise ValidationError({'scope': 'Organization-wide reports cannot include a unit or audience.'})
    elif scope == 'unit':
        if not unit or audience_id:
            raise ValidationError({'unit_id': 'A valid tenant unit is required for unit-restricted reports.'})
    elif scope == 'audience':
        if not audience or (unit and audience.unit_id != unit.unit_id):
            raise ValidationError({'audience_id': 'A valid audience in the selected unit is required.'})
        unit = audience.unit
    else:
        raise ValidationError({'scope': 'Select organization, unit, or audience.'})
    if not _allowed_scope(user, organization, scope, unit, audience):
        raise PermissionDenied('You do not have permission to request a report for this scope.')
    return unit, audience


def request_report(*, organization, user, validated_data, request):
    start_date, end_date = validated_data.get('start_date'), validated_data.get('end_date')
    # A bounded default prevents an accidental all-time export when the UI omits dates.
    if not start_date and not end_date:
        end_date = timezone.localdate()
        start_date = end_date - timedelta(days=30)
    elif start_date and not end_date:
        end_date = timezone.localdate()
    elif end_date and not start_date:
        start_date = end_date - timedelta(days=30)
    if start_date and end_date and start_date > end_date:
        raise ValidationError({'end_date': 'End date must be on or after start date.'})
    if start_date and end_date and (end_date - start_date).days > MAX_REPORT_RANGE_DAYS:
        raise ValidationError({'date_range': f'Report ranges cannot exceed {MAX_REPORT_RANGE_DAYS} days.'})
    report_type, scope = validated_data['report_type'], validated_data['scope']
    unit, audience = resolve_scope(user=user, organization=organization, scope=scope, unit_id=validated_data.get('unit_id'), audience_id=validated_data.get('audience_id'))
    if report_type == 'audience_report' and scope != 'audience':
        raise ValidationError({'scope': 'Audience Report requires an audience-restricted scope.'})
    if report_type == 'unit_overview' and scope == 'audience':
        raise ValidationError({'scope': 'Unit Overview cannot be audience-restricted.'})
    filters = {'start_date': start_date.isoformat(), 'end_date': end_date.isoformat(), 'date_range_label': f'{start_date.isoformat()} to {end_date.isoformat()}'}
    idem = request.headers.get('Idempotency-Key', '').strip()[:128]
    with transaction.atomic():
        if idem:
            existing = Reports.objects.select_for_update().filter(organization=organization, generated_by=user, idempotency_key=idem, status='generating').first()
            if existing:
                if (existing.scope, existing.unit_id, existing.audience_id) != (scope, getattr(unit, 'pk', None), getattr(audience, 'pk', None)):
                    raise ValidationError({'scope': 'This idempotency key belongs to a different report scope.'})
                return existing
        report_id = (Reports.objects.select_for_update().order_by('-report_id').values_list('report_id', flat=True).first() or 0) + 1
        name = validated_data.get('name') or f"{dict(Reports.REPORT_TYPES)[report_type]} - {timezone.localdate():%Y-%m-%d}"
        report = Reports.objects.create(report_id=report_id, organization=organization, generated_by=user, report_type=report_type, name=name[:255], scope=scope, unit=unit, audience=audience, filters=filters, requested_format='csv', status='generating', idempotency_key=idem or None)
        ReportGenerationJob.objects.create(report=report)
    log_tenant_action(organization=organization, actor_user=user, action='Report requested', action_category='report', target_entity_type='report', target_entity_id=report.report_id, target_display=report.name, unit=unit, audience=audience, request=request, metadata={'scope': scope, 'report_type': report_type})
    return report


def _scoped_sessions(report):
    qs = AttendanceSession.objects.filter(organization=report.organization)
    if report.unit_id: qs = qs.filter(unit_id=report.unit_id)
    if report.audience_id: qs = qs.filter(audience_id=report.audience_id)
    if report.filters.get('start_date'): qs = qs.filter(scheduled_start_at__date__gte=report.filters['start_date'])
    if report.filters.get('end_date'): qs = qs.filter(scheduled_start_at__date__lte=report.filters['end_date'])
    return qs


def _rows(report):
    if report.report_type == 'attendance_summary':
        sessions = _scoped_sessions(report); records = AttendanceRecord.objects.filter(session__in=sessions).annotate(effective_status=Coalesce('corrected_status', 'status'))
        total = records.count(); present = records.filter(effective_status__in=[AttendanceRecord.PRESENT, AttendanceRecord.LATE]).count()
        yield ['sessions', 'records', 'present_or_late', 'attendance_rate']; yield [sessions.count(), total, present, f'{(present / total * 100) if total else 0:.2f}%']; return
    if report.report_type == 'user_roster':
        qs = OrganizationUsers.objects.filter(organization=report.organization, is_active=True).select_related('user', 'unit')
        if report.unit_id: qs = qs.filter(unit_id=report.unit_id)
        if report.audience_id: qs = qs.filter(user__audiencemember__audience_id=report.audience_id, user__audiencemember__is_active=True)
        yield ['user_id', 'name', 'email', 'unit', 'membership_status']
        for m in qs.distinct(): yield [m.user_id, m.display_name or m.user.username, m.contact_email or m.user.email, m.unit.name if m.unit else '', m.membership_status]
        return
    if report.report_type == 'audience_report':
        audience = report.audience; members = AudienceMember.objects.filter(audience=audience, is_active=True).select_related('user')
        session_ids = _scoped_sessions(report).values_list('session_id', flat=True)
        yield ['audience', 'user_id', 'name', 'attendance_records', 'present_or_late']
        for member in members:
            r = AttendanceRecord.objects.filter(session_id__in=session_ids, user=member.user).annotate(effective_status=Coalesce('corrected_status', 'status')).aggregate(total=Count('record_id'), present=Count('record_id', filter=Q(effective_status__in=[AttendanceRecord.PRESENT, AttendanceRecord.LATE])))
            yield [audience.name, member.user_id, member.user.username, r['total'], r['present']]
        return
    yield ['unit', 'active_users', 'active_audiences', 'attendance_sessions', 'attendance_records']
    units = Unit.objects.filter(organization=report.organization, is_archived=False)
    if report.unit_id: units = units.filter(unit_id=report.unit_id)
    sessions = _scoped_sessions(report)
    for unit in units:
        yield [unit.name, OrganizationUsers.objects.filter(organization=report.organization, unit=unit, is_active=True).count(), OrganizationAudience.objects.filter(organization=report.organization, unit=unit, is_active=True).count(), sessions.filter(unit=unit).count(), AttendanceRecord.objects.filter(session__in=sessions.filter(unit=unit)).count()]


def generate_report(report_id):
    """Worker entry point; call only from a queue worker/management command."""
    with transaction.atomic():
        # Lock only the job row. Joining nullable report relations here makes
        # PostgreSQL reject FOR UPDATE on the outer-joined tables.
        job = ReportGenerationJob.objects.select_for_update().filter(report_id=report_id, status='queued').first()
        if not job: return False
        job.status, job.attempts, job.started_at = 'running', job.attempts + 1, timezone.now(); job.save(update_fields=['status', 'attempts', 'started_at'])
    report = job.report
    try:
        stream = io.StringIO(newline=''); writer = csv.writer(stream); [writer.writerow(row) for row in _rows(report)]
        content = stream.getvalue().encode('utf-8'); key = f'private/reports/{report.organization_id}/{report.report_id}-{hashlib.sha256(content).hexdigest()[:12]}.csv'
        key = get_report_storage().save(key, ContentFile(content))
        now = timezone.now(); report.status='ready'; report.file_key=key; report.file_name=f'{report.name}.csv'; report.file_size=len(content); report.content_type='text/csv'; report.completed_at=now; report.expires_at=now + DOWNLOAD_TTL; report.failure_code=None; report.failure_detail=None; report.save()
        job.status='completed'; job.finished_at=now; job.save(update_fields=['status','finished_at'])
        _notify(report, 'Your report is ready to download.')
        log_tenant_action(organization=report.organization, actor_user=report.generated_by, action='Report generation completed', action_category='report', target_entity_type='report', target_entity_id=report.report_id, target_display=report.name, unit=report.unit, audience=report.audience, metadata={'scope': report.scope})
        return True
    except Exception as exc:
        logger.exception('Report generation failed for %s', report_id)
        report.status='failed'; report.failure_code='generation_failed'; report.failure_detail=str(exc)[:4000]; report.save(update_fields=['status','failure_code','failure_detail','updated_at'])
        job.status='failed'; job.error_detail=str(exc)[:4000]; job.finished_at=timezone.now(); job.save(update_fields=['status','error_detail','finished_at'])
        _notify(report, SAFE_FAILURE_MESSAGE)
        log_tenant_action(organization=report.organization, actor_user=report.generated_by, action='Report generation failed', action_category='report', target_entity_type='report', target_entity_id=report.report_id, target_display=report.name, result='failed', reason='generation_failed', metadata={'scope': report.scope})
        return False


def _notify(report, message):
    # Legacy notifications use manually allocated integer ids.
    from api.models import Notifications
    notification_id = (Notifications.objects.order_by('-notification_id').values_list('notification_id', flat=True).first() or 0) + 1
    Notifications.objects.create(notification_id=notification_id, user=report.generated_by, message=message, status='unread', created_at=timezone.now().isoformat())


def signed_download_url(report, request):
    if report.status != 'ready' or not report.file_key or not report.expires_at or report.expires_at <= timezone.now() or not get_report_storage().exists(report.file_key): return None
    token = signing.dumps({'report_id': report.report_id, 'organization_id': report.organization_id, 'user_id': report.generated_by_id, 'file_key': report.file_key}, salt='report-download')
    return request.build_absolute_uri(f"{reverse('reports-download', kwargs={'pk': report.report_id})}?token={token}")


def expire_if_needed(report):
    if report.status == 'ready' and report.expires_at and report.expires_at <= timezone.now():
        report.status = 'expired'; report.save(update_fields=['status', 'updated_at'])
    return report
