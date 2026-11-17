"""Tenant-scoped aggregation for the Super Admin dashboard."""

from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from api.models import (
    AttendanceRecord,
    AttendanceRejectionEvent,
    AttendanceSession,
    AudienceMember,
    Invitations,
    OrganizationSubscription,
    Reports,
    SystemHealth,
    TenantAuditLog,
    Unit,
)


DASHBOARD_PERIOD_DAYS = 30
DUPLICATE_REJECTION_CODE = "ATTENDANCE_ALREADY_RECORDED"
HEALTHY_SERVICE_STATES = {"healthy", "ok", "operational", "up", "available"}


def _period_payload(start, end):
    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "days": DASHBOARD_PERIOD_DAYS,
    }


def _rate_metric(*, numerator, denominator, period, previous_numerator=None, previous_denominator=None):
    value = round((numerator / denominator) * 100, 2) if denominator else 0.0
    previous_value = (
        round((previous_numerator / previous_denominator) * 100, 2)
        if previous_denominator
        else 0.0
    )
    return {
        "available": True,
        "value": value,
        "numerator": numerator,
        "denominator": denominator,
        "period": period,
        "change_vs_previous_period": round(value - previous_value, 2),
        "change_unit": "percentage_points",
        "unavailable_reason": None,
    }


def _unavailable_metric(reason, period):
    return {
        "available": False,
        "value": None,
        "numerator": None,
        "denominator": None,
        "period": period,
        "change_vs_previous_period": None,
        "change_unit": "percentage_points",
        "unavailable_reason": reason,
    }


def _scope_queryset(queryset, unit, field="unit_id"):
    return queryset.filter(**{field: unit.unit_id}) if unit else queryset


def _attendance_counts(sessions):
    eligible = 0
    present = 0
    for session in sessions:
        eligible += AudienceMember.objects.filter(
            audience_id=session.audience_id,
            is_active=True,
        ).count()
        present += AttendanceRecord.objects.filter(
            session=session,
            status__in=(AttendanceRecord.PRESENT, AttendanceRecord.LATE),
        ).count()
    return eligible, present


def _metric_periods(now):
    current_start = now - timedelta(days=DASHBOARD_PERIOD_DAYS)
    previous_start = current_start - timedelta(days=DASHBOARD_PERIOD_DAYS)
    return current_start, previous_start


def _invitation_metrics(organization, unit, now, current_start, previous_start):
    invitations = Invitations.objects.filter(organization=organization)
    if unit:
        invitations = invitations.filter(invited_unit=unit)

    current = invitations.filter(created_at__gte=current_start, created_at__lte=now)
    previous = invitations.filter(created_at__gte=previous_start, created_at__lt=current_start)
    current_accepted = current.filter(status=Invitations.STATUS_ACCEPTED).count()
    previous_accepted = previous.filter(status=Invitations.STATUS_ACCEPTED).count()

    metric = _rate_metric(
        numerator=current_accepted,
        denominator=current.count(),
        period=_period_payload(current_start, now),
        previous_numerator=previous_accepted,
        previous_denominator=previous.count(),
    )
    metric["pending_count"] = invitations.filter(
        status=Invitations.STATUS_PENDING,
        expires_at__gt=now,
    ).count()
    metric["definition"] = (
        "Accepted invitations created during the period divided by all invitations "
        "created during the same period."
    )
    return metric


def _rejection_metrics(organization, unit, now, current_start, previous_start):
    current_records = AttendanceRecord.objects.filter(
        organization=organization,
        recorded_at_server__gte=current_start,
        recorded_at_server__lte=now,
    )
    previous_records = AttendanceRecord.objects.filter(
        organization=organization,
        recorded_at_server__gte=previous_start,
        recorded_at_server__lt=current_start,
    )
    current_rejections = AttendanceRejectionEvent.objects.filter(
        organization=organization,
        created_at__gte=current_start,
        created_at__lte=now,
    )
    previous_rejections = AttendanceRejectionEvent.objects.filter(
        organization=organization,
        created_at__gte=previous_start,
        created_at__lt=current_start,
    )

    if unit:
        current_records = current_records.filter(unit=unit)
        previous_records = previous_records.filter(unit=unit)
        # Rejection events are only unit-attributable when they reference a session.
        current_rejections = current_rejections.filter(session__unit=unit)
        previous_rejections = previous_rejections.filter(session__unit=unit)

    current_duplicate = current_rejections.filter(code=DUPLICATE_REJECTION_CODE).count()
    previous_duplicate = previous_rejections.filter(code=DUPLICATE_REJECTION_CODE).count()
    current_accepted = current_records.count()
    previous_accepted = previous_records.count()
    duplicate = _rate_metric(
        numerator=current_duplicate,
        denominator=current_accepted + current_rejections.count(),
        period=_period_payload(current_start, now),
        previous_numerator=previous_duplicate,
        previous_denominator=previous_accepted + previous_rejections.count(),
    )
    duplicate["flagged_duplicate_count"] = current_duplicate
    duplicate["definition"] = (
        "Rejected duplicate check-ins divided by accepted check-ins plus all rejected "
        "check-in attempts during the period."
    )

    failed_qr = _rate_metric(
        numerator=current_rejections.count(),
        denominator=current_accepted + current_rejections.count(),
        period=_period_payload(current_start, now),
        previous_numerator=previous_rejections.count(),
        previous_denominator=previous_accepted + previous_rejections.count(),
    )
    failed_qr["definition"] = (
        "Rejected QR check-in attempts divided by accepted check-ins plus rejected "
        "attempts during the period."
    )
    return duplicate, failed_qr


def _attention_queue(organization, unit, now):
    items = []

    records = AttendanceRecord.objects.filter(
        organization=organization,
        correction_reason__isnull=False,
    ).exclude(correction_reason="").select_related("session", "user")
    if unit:
        records = records.filter(unit=unit)
    for record in records.order_by("-updated_at")[:25]:
        items.append({
            "id": f"attendance-record:{record.record_id}",
            "severity": "warning",
            "title": "Attendance record requires review",
            "description": record.correction_reason,
            "timestamp": record.updated_at.isoformat(),
            "action_type": "attendance_record",
            "reference": {
                "session_id": str(record.session_id),
                "record_id": str(record.record_id),
            },
        })

    invitations = Invitations.objects.filter(
        organization=organization,
        status=Invitations.STATUS_PENDING,
        expires_at__isnull=False,
        expires_at__lte=now,
    ).select_related("invited_unit")
    if unit:
        invitations = invitations.filter(invited_unit=unit)
    for invitation in invitations.order_by("expires_at")[:25]:
        items.append({
            "id": f"invitation:{invitation.invite_id}",
            "severity": "critical",
            "title": "Invitation has expired",
            "description": f"The invitation for {invitation.invited_email} has passed its expiry time.",
            "timestamp": invitation.expires_at.isoformat(),
            "action_type": "invitation",
            "reference": {"invitation_id": invitation.invite_id},
        })

    reports = Reports.objects.filter(
        organization=organization,
        status="ready",
        expires_at__isnull=False,
        expires_at__lte=now,
    )
    if unit:
        reports = reports.filter(unit=unit)
    for report in reports.order_by("expires_at")[:25]:
        items.append({
            "id": f"report:{report.report_id}",
            "severity": "warning",
            "title": "Export link has expired",
            "description": report.name,
            "timestamp": report.expires_at.isoformat(),
            "action_type": "report",
            "reference": {"report_id": report.report_id},
        })

    return sorted(items, key=lambda item: item["timestamp"], reverse=True)[:50]


def _attendance_trend(organization, unit, today):
    start = today - timedelta(days=6)
    sessions = AttendanceSession.objects.filter(
        organization=organization,
        scheduled_date__gte=start,
        scheduled_date__lte=today,
    ).select_related("audience")
    sessions = _scope_queryset(sessions, unit)
    by_date = {}
    for offset in range(7):
        day = start + timedelta(days=offset)
        day_sessions = [session for session in sessions if session.scheduled_date == day]
        eligible, present = _attendance_counts(day_sessions)
        by_date[day.isoformat()] = {
            "date": day.isoformat(),
            "eligible_count": eligible,
            "present_count": present,
            "attendance_rate": round((present / eligible) * 100, 2) if eligible else 0.0,
        }
    return list(by_date.values())


def _unit_performance(organization, unit, current_start, now):
    units = Unit.objects.filter(organization=organization, is_archived=False).order_by("name")
    if unit:
        units = units.filter(pk=unit.pk)
    rows = []
    for candidate in units:
        sessions = list(AttendanceSession.objects.filter(
            organization=organization,
            unit=candidate,
            scheduled_start_at__gte=current_start,
            scheduled_start_at__lte=now,
        ).select_related("audience"))
        eligible, present = _attendance_counts(sessions)
        rows.append({
            "unit_id": candidate.unit_id,
            "unit_name": candidate.name,
            "eligible_count": eligible,
            "present_count": present,
            "attendance_rate": round((present / eligible) * 100, 2) if eligible else 0.0,
        })
    return rows


def _today_sessions(organization, unit, today):
    sessions = AttendanceSession.objects.filter(
        organization=organization,
        scheduled_date=today,
        status__in=(AttendanceSession.LIVE, AttendanceSession.SCHEDULED),
    ).select_related("unit", "audience").order_by("scheduled_start_at")
    sessions = _scope_queryset(sessions, unit)
    rows = []
    for session in sessions:
        eligible = AudienceMember.objects.filter(audience=session.audience, is_active=True).count()
        present = session.records.filter(
            status__in=(AttendanceRecord.PRESENT, AttendanceRecord.LATE),
        ).count()
        rows.append({
            "session_id": str(session.session_id),
            "name": session.name,
            "unit_name": session.unit.name,
            "audience_name": session.audience.name,
            "start_time": session.scheduled_start_at.isoformat(),
            "end_time": session.scheduled_end_at.isoformat(),
            "present_count": present,
            "eligible_count": eligible,
            "status": "active" if session.status == AttendanceSession.LIVE else "upcoming",
        })
    return rows


def _recent_activity(organization, unit):
    logs = TenantAuditLog.objects.filter(organization=organization).select_related(
        "actor_user", "unit", "audience"
    )
    if unit:
        logs = logs.filter(unit=unit)
    rows = []
    for log in logs.order_by("-created_at", "-id")[:5]:
        actor = None
        if log.actor_user:
            actor = (
                " ".join(filter(None, [log.actor_user.first_name, log.actor_user.last_name])).strip()
                or log.actor_user.username
                or log.actor_user.email
            )
        rows.append({
            "log_id": log.id,
            "event": log.action,
            "actor": actor,
            "target": log.target_display,
            "subject_type": log.target_entity_type,
            "scope": {
                "unit_id": log.unit_id,
                "unit_name": log.unit.name if log.unit else None,
                "audience_id": log.audience_id,
                "audience_name": log.audience.name if log.audience else None,
            },
            "timestamp": log.created_at.isoformat(),
            "outcome": log.result,
            "tone": {"success": "positive", "failed": "negative", "denied": "warning"}.get(log.result),
        })
    return rows


def _system_health(organization, subscription, attention_count):
    unhealthy_services = []
    for service in SystemHealth.objects.all():
        if (service.status or "").strip().lower() not in HEALTHY_SERVICE_STATES:
            unhealthy_services.append({
                "service": service.service_name,
                "status": service.status,
                "last_checked": service.last_checked,
            })

    failed_exports = Reports.objects.filter(organization=organization, status="failed").count()
    subscription_status = getattr(subscription, "status", None)
    if subscription_status in {"expired", "cancelled"} or unhealthy_services:
        state = "critical"
    elif subscription_status == "past_due" or failed_exports or attention_count:
        state = "attention"
    else:
        state = "healthy"

    conditions = []
    if subscription_status:
        conditions.append(f"subscription:{subscription_status}")
    if unhealthy_services:
        conditions.append(f"unhealthy_services:{len(unhealthy_services)}")
    if failed_exports:
        conditions.append(f"failed_exports:{failed_exports}")
    if attention_count:
        conditions.append(f"attention_items:{attention_count}")
    return {
        "state": state,
        "summary": ", ".join(conditions) if conditions else "No current tenant or service conditions require attention.",
        "attention_count": attention_count + failed_exports + len(unhealthy_services),
        "unhealthy_services": unhealthy_services,
    }


def build_super_admin_dashboard(*, organization, unit=None):
    now = timezone.now()
    today = timezone.localdate()
    current_start, previous_start = _metric_periods(now)
    period = _period_payload(current_start, now)

    subscription = OrganizationSubscription.objects.filter(organization=organization).select_related("plan").first()
    invitation_acceptance = _invitation_metrics(
        organization, unit, now, current_start, previous_start
    )
    duplicate_rate, failed_qr_rate = _rejection_metrics(
        organization, unit, now, current_start, previous_start
    )
    attention_queue = _attention_queue(organization, unit, now)

    summary_metrics = {
        "subscription": {
            "available": subscription is not None,
            "status": subscription.status if subscription else None,
            "plan_name": subscription.plan.plan if subscription and subscription.plan else None,
        },
        "invitation_acceptance_rate": invitation_acceptance,
        "attendance_dispute_rate": _unavailable_metric(
            "Attendance disputes are not represented by an existing model or service.", period
        ),
        "duplicate_attendance_rate": duplicate_rate,
        "late_sync_rate": _unavailable_metric(
            "Attendance records do not currently capture sync timing or offline sync outcomes.", period
        ),
        "failed_qr_validation_rate": failed_qr_rate,
    }

    return {
        "scope": {
            "type": "unit" if unit else "organization",
            "organization_id": organization.organization_id,
            "unit_id": unit.unit_id if unit else None,
        },
        "timezone": settings.TIME_ZONE,
        "generated_at": now.isoformat(),
        "dashboard_period": period,
        "summary_metrics": summary_metrics,
        "system_health": _system_health(organization, subscription, len(attention_queue)),
        "attention_queue": attention_queue,
        "attention_sources": {
            "attendance_records": "available",
            "invitations": "expired-only; no configured nearing-expiry threshold",
            "exports": "expired-only; no configured nearing-expiry threshold",
            "role_change_confirmations": "unavailable",
            "attendance_disputes": "unavailable",
        },
        "attendance_trend": _attendance_trend(organization, unit, today),
        "unit_performance": _unit_performance(organization, unit, current_start, now),
        "sessions": _today_sessions(organization, unit, today),
        "recent_activity": _recent_activity(organization, unit),
    }
