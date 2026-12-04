"""Audience dashboard projections over the existing attendance and lifecycle services."""

from collections import defaultdict
from datetime import datetime, time, timedelta

from django.conf import settings
from django.db.models import Count, OuterRef, Subquery
from django.db.models.functions import Coalesce
from django.utils import timezone

from api.models import AttendanceRecord, AttendanceSession
from api.services.member_service import active_audience_members, finalize_session
from api.services.session_service import close_elapsed_sessions
from api.services.unit_admin_dashboard_service import (
    COMPLETED_STATES, REPORTING_DAYS, TREND_DAYS, _attendance_totals,
    _attention_items, _rate, _recent_activity, _session_payload, _session_rows, _trend,
)


def _rows(queryset, organization, members_by_audience, now):
    """Use durable outcomes for closed sessions; current eligible roster for open sessions."""
    ids = list(queryset.values_list('pk', flat=True))
    for session_id in AttendanceSession.objects.filter(pk__in=ids).filter(
        status__in=COMPLETED_STATES, attendance_finalized_at__isnull=True,
    ).values_list('pk', flat=True):
        finalize_session(session_id, now)
    rows = list(_session_rows(queryset).annotate(outcome_count=Count('records', distinct=True)))
    # Retain real attendance after roster removals and mid-session joins.
    recorded_users = defaultdict(set)
    for session_id, user_id in AttendanceRecord.objects.filter(
        organization=organization, session_id__in=[row.pk for row in rows],
    ).values_list('session_id', 'user_id'):
        recorded_users[session_id].add(user_id)
    for row in rows:
        row.expected_count = row.outcome_count if row.status in COMPLETED_STATES else len(
            members_by_audience[row.audience_id] | recorded_users[row.pk]
        )
    return rows


def _payload(session, now):
    data = _session_payload(session, now)
    # The administrative contract exposes the persisted lifecycle separately from display state.
    data['status'] = session.status
    return data


def build_audience_admin_dashboard(*, organization, audiences):
    # Match the existing administrative dashboards' configured reporting timezone.
    with timezone.override(settings.TIME_ZONE):
        return _build_dashboard(organization, list(audiences))


def _build_dashboard(organization, audiences):
    now = timezone.now()
    today = timezone.localdate(now)
    start = timezone.make_aware(datetime.combine(today - timedelta(days=REPORTING_DAYS - 1), time.min))
    previous_start = start - timedelta(days=REPORTING_DAYS)
    day_start = timezone.make_aware(datetime.combine(today, time.min))
    day_end = timezone.make_aware(datetime.combine(today + timedelta(days=1), time.min))
    trend_start = timezone.make_aware(datetime.combine(today - timedelta(days=TREND_DAYS - 1), time.min))
    audience_ids = [a.pk for a in audiences]
    unit_ids = {a.unit_id for a in audiences}
    base = AttendanceSession.objects.filter(
        organization=organization, audience_id__in=audience_ids, unit_id__in=unit_ids,
    )
    close_elapsed_sessions(base, now)
    base = base.annotate(effective_end=Coalesce('actual_ended_at', 'scheduled_end_at'))
    members = defaultdict(set)
    for audience_id, user_id in active_audience_members(organization).filter(
        audience_id__in=audience_ids,
    ).values_list('audience_id', 'user_id'):
        members[audience_id].add(user_id)

    completed = base.filter(status__in=COMPLETED_STATES, effective_end__lte=now)
    current_rows = _rows(completed.filter(effective_end__gte=start), organization, members, now)
    previous_rows = _rows(completed.filter(effective_end__gte=previous_start, effective_end__lt=start), organization, members, now)
    current = _attendance_totals(current_rows)
    previous = _attendance_totals(previous_rows)
    change = round(current['rate'] - previous['rate'], 1)
    current['attendance_rate'] = current['rate']
    current['comparison'] = {
        'previous_rate': previous['rate'], 'change': change,
        'direction': 'up' if change > 0 else 'down' if change < 0 else 'flat',
    }

    active = base.filter(
        status=AttendanceSession.LIVE, actual_ended_at__isnull=True,
        scheduled_start_at__lte=now, scheduled_end_at__gt=now,
    )
    upcoming = base.filter(status=AttendanceSession.SCHEDULED, scheduled_start_at__gt=now)
    active_rows = _rows(active.order_by('scheduled_start_at', 'pk'), organization, members, now)
    today_rows = _rows(base.exclude(status=AttendanceSession.DRAFT).filter(
        scheduled_start_at__gte=day_start, scheduled_start_at__lt=day_end,
    ).order_by('scheduled_start_at', 'pk'), organization, members, now)
    recent_rows = _rows(base.exclude(status=AttendanceSession.DRAFT).order_by(
        '-scheduled_start_at', '-pk',
    )[:5], organization, members, now)

    audience_items = []
    from api.models import OrganizationAudience
    latest_ids = OrganizationAudience.objects.filter(pk__in=audience_ids[:10]).annotate(
        latest_id=Subquery(completed.filter(audience_id=OuterRef('pk')).order_by('-effective_end', '-pk').values('pk')[:1]),
    ).values_list('latest_id', flat=True)
    latest_by_audience = {s.audience_id: s for s in _rows(
        base.filter(pk__in=latest_ids), organization, members, now,
    )}
    upcoming_counts = dict(upcoming.values('audience_id').annotate(n=Count('pk')).values_list('audience_id', 'n'))
    upcoming_count = sum(upcoming_counts.values())
    for audience in audiences:
        # Reuse the established no-members attention rule with the actual active membership count.
        audience.member_count = len(members[audience.pk])
    for audience in audiences[:10]:
        latest = latest_by_audience.get(audience.pk)
        audience_items.append({
            'id': audience.pk, 'name': audience.name, 'audience_type': audience.audience_type,
            'unit_id': audience.unit_id, 'unit_name': audience.unit.name,
            'expected_members': audience.expected_member_count, 'member_count': audience.member_count,
            'upcoming_sessions': upcoming_counts.get(audience.pk, 0),
            'last_session_at': latest.scheduled_start_at.isoformat() if latest else None,
            'last_attendance_rate': _rate(latest.present_count + latest.late_count, latest.expected_count) if latest else None,
        })
    alerts = _attention_items(current_rows, audiences, limit=None)
    completion_times = {str(s.pk): s.effective_end.isoformat() for s in current_rows}
    # The no-members management page is not available to Audience Admins: point at the scoped dashboard.
    for alert in alerts:
        if alert['type'] == 'audience_no_members':
            alert['action_url'] = f"/dashboard?audience_id={alert['audience_id']}"
        else:
            alert['occurred_at'] = completion_times[alert['session_id']]
    alerts.sort(key=lambda item: (item['occurred_at'], item['id']), reverse=True)
    cancelled = base.filter(status=AttendanceSession.CANCELLED, scheduled_start_at__gte=start, scheduled_start_at__lte=now).count()
    unique_members = set().union(*members.values()) if members else set()
    return {
        'generated_at': now.isoformat(), 'timezone': settings.TIME_ZONE,
        'reporting_period': {
            'current_start': start.date().isoformat(), 'current_end': today.isoformat(),
            'previous_start': previous_start.date().isoformat(),
            'previous_end': (start.date() - timedelta(days=1)).isoformat(), 'days': REPORTING_DAYS,
        },
        'summary': {
            'total_audiences': len(audiences), 'total_members': len(unique_members),
            'active_sessions': len(active_rows), 'upcoming_sessions': upcoming_count,
            'completed_sessions': len(current_rows), 'attendance_rate': current['rate'],
            'attention_required_count': len(alerts),
        },
        'attendance': current,
        'session_activity': {
            'active': len(active_rows), 'upcoming': upcoming_count,
            'completed': len(current_rows), 'cancelled': cancelled,
            'active_sessions': [_payload(s, now) for s in active_rows],
            'today_sessions': [_payload(s, now) for s in today_rows],
            'recent_sessions': [_payload(s, now) for s in recent_rows],
        },
        'audiences': {
            'total': len(audiences), 'active': sum(a.is_active for a in audiences),
            'inactive': sum(not a.is_active for a in audiences), 'items': audience_items,
        },
        'attention_required': alerts[:10],
        'recent_activity': _recent_activity(organization, unit_ids, audience_ids),
        'attendance_trend': _trend(
            [s for s in current_rows if s.effective_end >= trend_start], today, end_field='effective_end',
        ) if audiences else [],
    }
