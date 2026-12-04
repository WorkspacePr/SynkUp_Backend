"""Tenant- and unit-scoped aggregation for the Unit Admin dashboard."""

from collections import defaultdict
from datetime import datetime, time, timedelta

from django.conf import settings
from django.db.models import Count, Max, Q
from django.utils import timezone

from api.models import (
    AttendanceRecord,
    AttendanceSession,
    AudienceMember,
    OrganizationAudience,
    TenantAuditLog,
)


REPORTING_DAYS = 30
TREND_DAYS = 7
LOW_ATTENDANCE_THRESHOLD = float(
    getattr(settings, "UNIT_DASHBOARD_LOW_ATTENDANCE_THRESHOLD", 60.0)
)
COMPLETED_STATES = (
    AttendanceSession.COMPLETED,
    AttendanceSession.LOCKED,
    AttendanceSession.ARCHIVED,
)


def _rate(attended, expected):
    return round((attended / expected) * 100, 1) if expected else 0.0


def _session_rows(queryset):
    """Attach all counts needed by dashboard consumers in one query."""
    return queryset.annotate(
        expected_count=Count(
            "audience__members",
            filter=Q(audience__members__is_active=True),
            distinct=True,
        ),
        present_count=Count(
            "records",
            filter=(
                Q(records__corrected_status=AttendanceRecord.PRESENT)
                | Q(
                    records__corrected_status__isnull=True,
                    records__status=AttendanceRecord.PRESENT,
                )
            ),
            distinct=True,
        ),
        late_count=Count(
            "records",
            filter=(
                Q(records__corrected_status=AttendanceRecord.LATE)
                | Q(
                    records__corrected_status__isnull=True,
                    records__status=AttendanceRecord.LATE,
                )
            ),
            distinct=True,
        ),
    ).select_related("unit", "audience")


def _attendance_totals(rows):
    present = sum(row.present_count for row in rows)
    late = sum(row.late_count for row in rows)
    expected = sum(row.expected_count for row in rows)
    absent = max(expected - present - late, 0)
    return {
        "present": present,
        "late": late,
        "absent": absent,
        "excused": 0,
        "total_expected": expected,
        "rate": _rate(present + late, expected),
    }


def _session_payload(session, now):
    attended = session.present_count + session.late_count
    if session.status == AttendanceSession.LIVE:
        status = "active"
    elif session.status == AttendanceSession.SCHEDULED and session.scheduled_start_at > now:
        status = "upcoming"
    elif session.status in COMPLETED_STATES:
        status = "completed"
    elif session.status == AttendanceSession.CANCELLED:
        status = "cancelled"
    else:
        status = session.status.lower()
    return {
        "id": str(session.session_id),
        "name": session.name,
        "audience_id": session.audience_id,
        "audience_name": session.audience.name,
        "unit_id": session.unit_id,
        "unit_name": session.unit.name,
        "starts_at": session.scheduled_start_at.isoformat(),
        "ends_at": session.scheduled_end_at.isoformat(),
        "display_status": session.display_status(now),
        "status": status,
        "expected_count": session.expected_count,
        "present_count": session.present_count,
        "late_count": session.late_count,
        "absent_count": max(session.expected_count - attended, 0),
        "attendance_rate": _rate(attended, session.expected_count),
    }


def _audience_section(organization, unit_ids, now, audience_ids=None):
    base = OrganizationAudience.objects.filter(
        organization=organization,
        unit_id__in=unit_ids,
        is_archived=False,
    )
    if audience_ids is not None:
        base = base.filter(audience_id__in=audience_ids)
    counts = base.aggregate(
        total=Count("audience_id"),
        active=Count("audience_id", filter=Q(is_active=True)),
        inactive=Count("audience_id", filter=Q(is_active=False)),
    )
    audiences = list(
        base.annotate(
            member_count=Count(
                "members__user_id",
                filter=Q(members__is_active=True),
                distinct=True,
            ),
            upcoming_sessions=Count(
                "attendance_sessions",
                filter=Q(
                    attendance_sessions__status=AttendanceSession.SCHEDULED,
                    attendance_sessions__scheduled_start_at__gt=now,
                ),
                distinct=True,
            ),
            last_session_at=Max(
                "attendance_sessions__scheduled_start_at",
                filter=Q(attendance_sessions__status__in=COMPLETED_STATES),
            ),
        ).select_related("unit").order_by("name", "audience_id")[:10]
    )

    audience_ids = [audience.audience_id for audience in audiences]
    completed = list(
        _session_rows(
            AttendanceSession.objects.filter(
                organization=organization,
                audience_id__in=audience_ids,
                status__in=COMPLETED_STATES,
            ).order_by("-scheduled_end_at")
        )
    )
    latest_by_audience = {}
    for session in completed:
        latest_by_audience.setdefault(session.audience_id, session)

    items = []
    for audience in audiences:
        latest = latest_by_audience.get(audience.audience_id)
        items.append({
            "id": audience.audience_id,
            "name": audience.name,
            "audience_type": audience.audience_type,
            "unit_id": audience.unit_id,
            "unit_name": audience.unit.name,
            "expected_members": audience.expected_member_count,
            "member_count": audience.member_count,
            "upcoming_sessions": audience.upcoming_sessions,
            "last_session_at": audience.last_session_at.isoformat() if audience.last_session_at else None,
            "last_attendance_rate": (
                _rate(latest.present_count + latest.late_count, latest.expected_count)
                if latest else None
            ),
        })
    return {**counts, "items": items}, audiences


def _trend(rows, today, end_field="scheduled_end_at"):
    values = defaultdict(lambda: {"present": 0, "late": 0, "expected": 0})
    for session in rows:
        bucket = values[timezone.localtime(getattr(session, end_field)).date()]
        bucket["present"] += session.present_count
        bucket["late"] += session.late_count
        bucket["expected"] += session.expected_count

    result = []
    start = today - timedelta(days=TREND_DAYS - 1)
    for offset in range(TREND_DAYS):
        day = start + timedelta(days=offset)
        value = values[day]
        absent = max(value["expected"] - value["present"] - value["late"], 0)
        result.append({
            "period": day.isoformat(),
            "label": day.strftime("%a"),
            "present": value["present"],
            "late": value["late"],
            "absent": absent,
            "rate": _rate(value["present"] + value["late"], value["expected"]),
        })
    return result


def _attention_items(completed_rows, audiences, limit=10):
    items = []
    for session in completed_rows:
        rate = _rate(session.present_count + session.late_count, session.expected_count)
        if session.expected_count and rate < LOW_ATTENDANCE_THRESHOLD:
            items.append({
                "id": f"low-attendance:{session.session_id}",
                "type": "low_attendance",
                "severity": "warning",
                "title": "Attendance below target",
                "description": f"{session.audience.name} recorded {rate:.1f}% attendance.",
                "unit_id": session.unit_id,
                "audience_id": session.audience_id,
                "session_id": str(session.session_id),
                "occurred_at": session.scheduled_end_at.isoformat(),
                "action_url": f"/dashboard/attendance?sessionId={session.session_id}",
            })
    for audience in audiences:
        if audience.member_count == 0:
            items.append({
                "id": f"audience-no-members:{audience.audience_id}",
                "type": "audience_no_members",
                "severity": "warning",
                "title": "Audience has no members",
                "description": f"{audience.name} has no active audience members.",
                "unit_id": audience.unit_id,
                "audience_id": audience.audience_id,
                "session_id": None,
                "occurred_at": audience.updated_at.isoformat(),
                "action_url": f"/dashboard/audiences/{audience.audience_id}",
            })
    return sorted(items, key=lambda item: item["occurred_at"], reverse=True)[:limit]


def _recent_activity(organization, unit_ids, audience_ids=None):
    logs = TenantAuditLog.objects.filter(
        organization=organization,
        unit_id__in=unit_ids,
    )
    if audience_ids is not None:
        logs = logs.filter(audience_id__in=audience_ids)
    logs = logs.select_related("actor_user", "unit", "audience").order_by("-created_at", "-id")[:10]
    result = []
    for log in logs:
        actor_name = None
        if log.actor_user:
            actor_name = (
                " ".join(filter(None, [
                    log.actor_user.first_name,
                    log.actor_user.last_name,
                ])).strip()
                or log.actor_user.username
                or log.actor_user.email
            )
        session_id = log.metadata.get("session_id") if isinstance(log.metadata, dict) else None
        if not session_id and log.target_entity_type == "attendance_session":
            session_id = log.target_entity_id
        result.append({
            "id": str(log.id),
            "type": log.action_category,
            "title": log.action,
            "description": log.reason or log.target_display,
            "actor_name": actor_name,
            "unit_id": log.unit_id,
            "audience_id": log.audience_id,
            "session_id": str(session_id) if session_id else None,
            "occurred_at": log.created_at.isoformat(),
        })
    return result


def build_unit_admin_dashboard(*, organization, units, selected_unit=None, audience_ids=None):
    from api.services.session_service import close_elapsed_sessions
    now = timezone.now()
    today = timezone.localdate()
    current_start = timezone.make_aware(
        datetime.combine(today - timedelta(days=REPORTING_DAYS - 1), time.min)
    )
    previous_start = current_start - timedelta(days=REPORTING_DAYS)
    trend_start = timezone.make_aware(
        datetime.combine(today - timedelta(days=TREND_DAYS - 1), time.min)
    )
    units = list(units)
    unit_ids = [unit.unit_id for unit in units]

    base_sessions = AttendanceSession.objects.filter(
        organization=organization,
        unit_id__in=unit_ids,
    )
    if audience_ids is not None:
        base_sessions = base_sessions.filter(audience_id__in=audience_ids)
    close_elapsed_sessions(base_sessions, now)
    current_completed = list(_session_rows(base_sessions.filter(
        status__in=COMPLETED_STATES,
        scheduled_end_at__gte=current_start,
        scheduled_end_at__lte=now,
    )))
    previous_completed = list(_session_rows(base_sessions.filter(
        status__in=COMPLETED_STATES,
        scheduled_end_at__gte=previous_start,
        scheduled_end_at__lt=current_start,
    )))
    trend_completed = list(_session_rows(base_sessions.filter(
        status__in=COMPLETED_STATES,
        scheduled_end_at__gte=trend_start,
        scheduled_end_at__lte=now,
    )))

    current_attendance = _attendance_totals(current_completed)
    previous_attendance = _attendance_totals(previous_completed)
    change = round(current_attendance["rate"] - previous_attendance["rate"], 1)
    current_attendance["comparison"] = {
        "previous_rate": previous_attendance["rate"],
        "change": change,
        "direction": "up" if change > 0 else "down" if change < 0 else "flat",
    }

    active_count = base_sessions.filter(status=AttendanceSession.LIVE).count()
    upcoming_count = base_sessions.filter(
        status=AttendanceSession.SCHEDULED,
        scheduled_start_at__gt=now,
    ).count()
    completed_count = len(current_completed)
    cancelled_count = base_sessions.filter(
        status=AttendanceSession.CANCELLED,
        scheduled_start_at__gte=current_start,
        scheduled_start_at__lte=now,
    ).count()

    recent_sessions = list(_session_rows(base_sessions.exclude(
        status=AttendanceSession.DRAFT,
    ).order_by("-scheduled_start_at")[:5]))
    audience_section, audience_rows = _audience_section(organization, unit_ids, now, audience_ids)
    member_queryset = AudienceMember.objects.filter(
        audience__organization=organization,
        audience__unit_id__in=unit_ids,
        audience__is_archived=False,
        is_active=True,
    )
    if audience_ids is not None:
        member_queryset = member_queryset.filter(audience_id__in=audience_ids)
    total_members = member_queryset.values("user_id").distinct().count()

    accessible_units = [{"id": unit.unit_id, "name": unit.name} for unit in units]
    return {
        "generated_at": now.isoformat(),
        "timezone": settings.TIME_ZONE,
        "reporting_period": {
            "current_start": current_start.date().isoformat(),
            "current_end": today.isoformat(),
            "previous_start": previous_start.date().isoformat(),
            "previous_end": (current_start.date() - timedelta(days=1)).isoformat(),
            "days": REPORTING_DAYS,
        },
        "scope": {
            "tenant_id": organization.organization_id,
            "tenant_name": organization.name,
            "unit_id": selected_unit.unit_id if selected_unit else None,
            "unit_name": selected_unit.name if selected_unit else None,
            "is_aggregate": selected_unit is None,
            "accessible_units": accessible_units,
        },
        "summary": {
            "total_audiences": audience_section["total"],
            "total_members": total_members,
            "active_sessions": active_count,
            "upcoming_sessions": upcoming_count,
            "completed_sessions": completed_count,
            "attendance_rate": current_attendance["rate"],
        },
        "attendance": current_attendance,
        "session_activity": {
            "active": active_count,
            "upcoming": upcoming_count,
            "completed": completed_count,
            "cancelled": cancelled_count,
            "recent_sessions": [_session_payload(session, now) for session in recent_sessions],
        },
        "audiences": audience_section,
        "attendance_trend": _trend(trend_completed, today),
        "attention_required": _attention_items(current_completed, audience_rows),
        "recent_activity": _recent_activity(organization, unit_ids, audience_ids),
    }
