"""OpenAPI contract for the tenant Audience Admin dashboard."""

from drf_spectacular.utils import OpenApiExample, OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import serializers

from api.docs.unit_admin_dashboard_docs import (
    DASHBOARD_TAG, UnitAdminDashboardResponseSerializer, UnitOptionSerializer,
    UnitDashboardSessionSerializer, UnitDashboardSessionActivitySerializer,
    UnitDashboardSummarySerializer, UnitDashboardAttendanceSerializer,
)


class AudienceDashboardOptionSerializer(UnitOptionSerializer):
    unit_id = serializers.IntegerField()
    unit_name = serializers.CharField()


class AudienceDashboardScopeSerializer(serializers.Serializer):
    tenant_id = serializers.IntegerField()
    tenant_name = serializers.CharField()
    audience_id = serializers.IntegerField(allow_null=True)
    audience_name = serializers.CharField(allow_null=True)
    unit_id = serializers.IntegerField(allow_null=True)
    unit_name = serializers.CharField(allow_null=True)
    is_aggregate = serializers.BooleanField()
    accessible_audiences = AudienceDashboardOptionSerializer(many=True)


class AudienceDashboardSessionSerializer(UnitDashboardSessionSerializer):
    status = serializers.ChoiceField(choices=('DRAFT', 'SCHEDULED', 'LIVE', 'COMPLETED', 'LOCKED', 'ARCHIVED', 'CANCELLED', 'EXPIRED'))
    display_status = serializers.ChoiceField(choices=('draft', 'scheduled', 'ready_to_start', 'active', 'completed', 'locked', 'archived', 'cancelled', 'expired'))


class AudienceDashboardSessionActivitySerializer(UnitDashboardSessionActivitySerializer):
    recent_sessions = AudienceDashboardSessionSerializer(many=True)
    active_sessions = AudienceDashboardSessionSerializer(many=True)
    today_sessions = AudienceDashboardSessionSerializer(many=True)


class AudienceDashboardSummarySerializer(UnitDashboardSummarySerializer):
    total_members = serializers.IntegerField(help_text='Distinct current active audience members with active organisation membership and active user accounts. Roles alone do not count.')
    attention_required_count = serializers.IntegerField(help_text='Total current actionable issues before the ten-item display limit.')


class AudienceDashboardAttendanceSerializer(UnitDashboardAttendanceSerializer):
    rate = serializers.FloatField(min_value=0, max_value=100, help_text='Attendance percentage from 0 to 100, rounded to one decimal.')
    attendance_rate = serializers.FloatField(min_value=0, max_value=100, help_text='Alias of rate.')
    total_expected = serializers.IntegerField(help_text='Durable PRESENT, LATE and ABSENT outcomes after the existing absence finaliser; each member is counted once per session.')


class AudienceAdminDashboardResponseSerializer(UnitAdminDashboardResponseSerializer):
    scope = AudienceDashboardScopeSerializer()
    session_activity = AudienceDashboardSessionActivitySerializer()
    summary = AudienceDashboardSummarySerializer()
    attendance = AudienceDashboardAttendanceSerializer()


class AudienceAdminDashboardEnvelopeSerializer(serializers.Serializer):
    success = serializers.BooleanField()
    data = AudienceAdminDashboardResponseSerializer()
    message = serializers.CharField()
    errors = serializers.JSONField(allow_null=True)


def _example(audience_ids, *, members=0):
    """Documentation examples only; never used by runtime responses."""
    options = [{'id': pk, 'name': f'Audience {pk}', 'unit_id': 5, 'unit_name': 'Main Campus'} for pk in audience_ids]
    selected = options[0] if len(options) == 1 else None
    data = {
        'generated_at': '2026-12-03T10:00:00Z', 'timezone': 'UTC',
        'reporting_period': {'current_start': '2026-11-04', 'current_end': '2026-12-03', 'previous_start': '2026-10-05', 'previous_end': '2026-11-03', 'days': 30},
        'scope': {'tenant_id': 1, 'tenant_name': 'Example University',
                  'audience_id': selected['id'] if selected else None, 'audience_name': selected['name'] if selected else None,
                  'unit_id': 5 if selected else None, 'unit_name': 'Main Campus' if selected else None,
                  'is_aggregate': selected is None, 'accessible_audiences': options},
        'summary': {'total_audiences': len(options), 'total_members': members, 'active_sessions': 0, 'upcoming_sessions': 0, 'completed_sessions': 0, 'attendance_rate': 0.0, 'attention_required_count': 0},
        'attendance': {'present': 0, 'late': 0, 'absent': 0, 'excused': 0, 'total_expected': 0, 'rate': 0.0, 'attendance_rate': 0.0,
                       'comparison': {'previous_rate': 0.0, 'change': 0.0, 'direction': 'flat'}},
        'session_activity': {'active': 0, 'upcoming': 0, 'completed': 0, 'cancelled': 0, 'active_sessions': [], 'today_sessions': [], 'recent_sessions': []},
        'audiences': {'total': len(options), 'active': len(options), 'inactive': 0, 'items': [
            {**option, 'audience_type': 'team', 'expected_members': None, 'member_count': members,
             'upcoming_sessions': 0, 'last_session_at': None, 'last_attendance_rate': None} for option in options]},
        'attention_required': [], 'recent_activity': [], 'attendance_trend': [],
    }
    if options:
        from datetime import date, timedelta
        data['attendance_trend'] = [
            {'period': (date(2026, 11, 27) + timedelta(days=i)).isoformat(),
             'label': (date(2026, 11, 27) + timedelta(days=i)).strftime('%a'),
             'present': 0, 'late': 0, 'absent': 0, 'rate': 0.0} for i in range(7)
        ]
    if selected and not members:
        data['summary']['attention_required_count'] = 1
        data['attention_required'] = [{
            'id': f"audience-no-members:{selected['id']}", 'type': 'audience_no_members', 'severity': 'warning',
            'title': 'Audience has no members', 'description': f"{selected['name']} has no active audience members.",
            'unit_id': 5, 'audience_id': selected['id'], 'session_id': None,
            'occurred_at': '2026-12-03T09:00:00Z', 'action_url': f"/dashboard?audience_id={selected['id']}",
        }]
    return {'success': True, 'data': data, 'message': 'Audience Admin dashboard retrieved', 'errors': None}


audience_admin_dashboard_docs = extend_schema(
    tags=[DASHBOARD_TAG],
    summary="Get the tenant Audience Admin dashboard",
    description=(
        "Returns attendance, session activity, audiences, seven-day attendance trends, attention items "
        "and recent audit activity. Audience Admins see only assigned audiences; Unit Admins may view "
        "audiences in assigned units, and Super Admins may view all tenant audiences. Active membership "
        "is required. Archived audiences are excluded. Without audience_id, a single accessible audience "
        "is selected automatically, otherwise all accessible audiences are aggregated. The selector list "
        "always includes the complete accessible scope. No assignments returns an empty dashboard. "
        "Every section and elapsed-session closure is audience-scoped. Unit-only audit events are excluded. "
        "The reporting period is 30 calendar days including today with the preceding 30-day comparison, "
        "using settings.TIME_ZONE. Date boundaries are inclusive local calendar dates; the current period "
        "ends at generated_at and the previous period ends exclusively at current_start midnight. "
        "Completed-session counts, attendance and low-attendance alerts use actual_ended_at (scheduled_end_at "
        "fallback) within that window. The existing finaliser supplies ABSENT outcomes only for active audience "
        "members who joined before session start and have active organisation membership; stored outcomes are "
        "retained after roster changes. No historical removed-member absences are invented. PRESENT plus LATE "
        "counts as attended, corrected statuses take precedence, and each stored member/session outcome counts "
        "once. Excused is zero because it is unsupported. All rates are 0–100, one decimal; change is percentage "
        "points. Empty denominators give zero. Open-session expected_count is the current active eligible roster "
        "union actual recorded members; absent_count is the outstanding remainder, not a final absence verdict. "
        "summary.total_members is a distinct count now, not a period sum. Active counts/lists require persisted "
        "LIVE, start <= generated_at < end, and no actual end. Upcoming counts are all future SCHEDULED sessions "
        "with no reporting-window cap; ready-to-start SCHEDULED sessions are not LIVE. Cancelled counts use "
        "scheduled start within the current period. today_sessions contains all non-draft sessions starting "
        "between local midnight inclusive and next midnight exclusive, ascending start/ID; active_sessions "
        "contains every currently live session, also ascending start/ID, including sessions starting yesterday. "
        "recent_sessions contains five non-draft sessions descending start/ID (future sessions can appear). "
        "status is the uppercase persisted lifecycle; display_status is the model's lowercase display state. "
        "Trend buckets are local midnight-to-midnight, labelled by effective completion date, oldest first, "
        "for today and six preceding days; today's bucket ends at generated_at. Unassigned scopes return empty "
        "arrays including trend. Assigned audiences with no sessions have seven zero trend buckets. Audience, "
        "attention and audit lists are capped at ten. attention_required_count counts all issues before truncation. "
        "Alerts are only low_attendance and audience_no_members (warning), use stable IDs and action_url targets; "
        "there is no persisted dismissal endpoint. Low attendance uses UNIT_DASHBOARD_LOW_ATTENDANCE_THRESHOLD "
        "(default 60%). No-members alerts use current membership. Audit entries are the ten newest by timestamp/ID, "
        "with no reporting-window filter; actor_name is shown only for scoped events. No tenant-wide audit events "
        "are included. Actor names may use existing username/email display fallback."
    ),
    parameters=[OpenApiParameter(
        "audience_id", int, required=False,
        description="Optional positive audience primary key within the caller's tenant and assigned scope.",
    )],
    responses={
        200: AudienceAdminDashboardEnvelopeSerializer,
        400: OpenApiResponse(description="Malformed audience_id or missing tenant context"),
        401: OpenApiResponse(description="Authentication required"),
        403: OpenApiResponse(description="Inactive membership, disallowed role or audience outside assigned scope"),
        404: OpenApiResponse(description="Audience does not exist in the active tenant or is archived"),
    },
    examples=[
        OpenApiExample('Single audience', value=_example([12], members=2), response_only=True, status_codes=['200']),
        OpenApiExample('Aggregate audiences', value=_example([12, 13], members=2), response_only=True, status_codes=['200']),
        OpenApiExample('Empty audience', value=_example([12]), response_only=True, status_codes=['200']),
        OpenApiExample('No assigned audiences', value=_example([]), response_only=True, status_codes=['200']),
    ],
)
