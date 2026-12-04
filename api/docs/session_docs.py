"""Tenant Attendance and Session API documentation for drf-spectacular."""

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiExample, OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import serializers

from api.session_serializers import AttendanceCorrectionRequestSerializer, SessionSerializer


SESSION_TAG = "Tenant - Attendance"


class SessionScopeSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()


class SessionListItemSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    organization = serializers.IntegerField()
    unit = SessionScopeSerializer()
    audience = SessionScopeSerializer()
    created_by = serializers.JSONField()
    name = serializers.CharField()
    scheduled_date = serializers.DateField()
    scheduled_start_at = serializers.DateTimeField()
    scheduled_end_at = serializers.DateTimeField()
    actual_started_at = serializers.DateTimeField(allow_null=True)
    actual_ended_at = serializers.DateTimeField(allow_null=True)
    late_allowance_minutes = serializers.IntegerField()
    eligibility_rule = serializers.JSONField()
    qr_refresh_interval_seconds = serializers.IntegerField()
    status = serializers.ChoiceField(choices=("active", "completed", "locked", "archived", "draft", "scheduled", "cancelled", "expired"))
    display_status = serializers.CharField(help_text="Scheduled sessions become ready_to_start during their window. At the cutoff a live session is completed and an unstarted session is expired.")
    is_archived = serializers.BooleanField()
    locked_at = serializers.DateTimeField(allow_null=True)
    version = serializers.IntegerField()
    cancellation_reason = serializers.CharField(allow_null=True)
    created_at = serializers.DateTimeField()
    updated_at = serializers.DateTimeField()
    actions = serializers.JSONField()
    present = serializers.IntegerField()
    eligible = serializers.IntegerField()
    flags = serializers.IntegerField()


class PaginationDataSerializer(serializers.Serializer):
    results = SessionListItemSerializer(many=True)
    count = serializers.IntegerField()
    page = serializers.IntegerField()
    page_size = serializers.IntegerField()
    next = serializers.URLField(allow_null=True)
    previous = serializers.URLField(allow_null=True)


class SessionListResponseSerializer(serializers.Serializer):
    success = serializers.BooleanField()
    data = PaginationDataSerializer()
    message = serializers.CharField()
    errors = serializers.JSONField(allow_null=True)


class SessionResponseSerializer(serializers.Serializer):
    success = serializers.BooleanField()
    data = SessionSerializer()
    message = serializers.CharField()
    errors = serializers.JSONField(allow_null=True)


class AttendanceOverviewDataSerializer(serializers.Serializer):
    total_sessions = serializers.IntegerField()
    active_sessions = serializers.IntegerField()
    flagged_attendance_records = serializers.IntegerField()
    validation_mode = serializers.CharField()
    validation_description = serializers.CharField()
    average_attendance_rate = serializers.FloatField()


class AttendanceOverviewResponseSerializer(serializers.Serializer):
    success = serializers.BooleanField()
    data = AttendanceOverviewDataSerializer()
    message = serializers.CharField()
    errors = serializers.JSONField(allow_null=True)


class AttendanceSummaryDataSerializer(serializers.Serializer):
    eligible_count = serializers.IntegerField()
    checked_in_count = serializers.IntegerField()
    present_count = serializers.IntegerField()
    late_count = serializers.IntegerField()
    flagged_count = serializers.IntegerField()
    rejected_scan_count = serializers.IntegerField()
    attendance_percentage = serializers.FloatField()
    last_updated_at = serializers.DateTimeField()


class AttendanceSummaryResponseSerializer(serializers.Serializer):
    success = serializers.BooleanField()
    data = AttendanceSummaryDataSerializer()
    message = serializers.CharField()
    errors = serializers.JSONField(allow_null=True)


class AttendanceRosterItemSerializer(serializers.Serializer):
    id = serializers.UUIDField(allow_null=True)
    user_name = serializers.CharField()
    member_id = serializers.CharField(allow_null=True)
    check_in_time = serializers.DateTimeField(allow_null=True)
    status = serializers.ChoiceField(choices=("Present", "Late", "Flagged", "Absent"))
    method = serializers.CharField(allow_null=True)
    notes = serializers.CharField(allow_null=True)


class AttendanceRosterPageSerializer(serializers.Serializer):
    results = AttendanceRosterItemSerializer(many=True)
    count = serializers.IntegerField()
    page = serializers.IntegerField()
    page_size = serializers.IntegerField()
    next = serializers.URLField(allow_null=True)
    previous = serializers.URLField(allow_null=True)
    eligible_count = serializers.IntegerField()


class AttendanceRosterResponseSerializer(serializers.Serializer):
    success = serializers.BooleanField()
    data = AttendanceRosterPageSerializer()
    message = serializers.CharField()
    errors = serializers.JSONField(allow_null=True)


class SessionActionRequestSerializer(serializers.Serializer):
    version = serializers.IntegerField(required=False)
    reason = serializers.CharField(required=False, allow_blank=True)


class SessionLateAllowanceRequestSerializer(serializers.Serializer):
    version = serializers.IntegerField()
    late_allowance_minutes = serializers.IntegerField(min_value=0, max_value=120)


class SessionExtendRequestSerializer(serializers.Serializer):
    version = serializers.IntegerField()
    scheduled_end_at = serializers.DateTimeField()


class SessionCorrectionEnvelopeSerializer(serializers.Serializer):
    success = serializers.BooleanField()
    data = serializers.JSONField()
    message = serializers.CharField()
    errors = serializers.JSONField(allow_null=True)


list_sessions_docs = extend_schema(
    tags=[SESSION_TAG], summary="List attendance sessions",
    description=("Returns sessions visible in the current tenant scope. Super Admins see the organization; "
                 "Unit Admins and Audience Admins are restricted to their assigned scopes. Each row includes "
                 "attendance counts for the Attendance screen."),
    parameters=[
        OpenApiParameter("search", str, description="Search session, unit, or audience name."),
        OpenApiParameter("name", str, description="Case-insensitive session-name filter."),
        OpenApiParameter("unit", str, description="Unit ID or partial unit name."),
        OpenApiParameter("audience", str, description="Audience ID or partial audience name."),
        OpenApiParameter("unit_id", int, description="Exact unit ID filter."),
        OpenApiParameter("audience_id", int, description="Exact audience ID filter."),
        OpenApiParameter("status", str, enum=("active", "completed", "locked", "archived", "draft", "scheduled", "cancelled", "expired")),
        OpenApiParameter("flag_state", str, enum=("all", "flagged", "clear"), default="all"),
        OpenApiParameter("date_from", str, description="Inclusive scheduled-date lower bound (YYYY-MM-DD)."),
        OpenApiParameter("date_to", str, description="Inclusive scheduled-date upper bound (YYYY-MM-DD)."),
        OpenApiParameter("page", int), OpenApiParameter("page_size", int),
    ], responses={200: SessionListResponseSerializer},
)

retrieve_session_docs = extend_schema(
    tags=[SESSION_TAG], summary="Retrieve session details",
    description="Returns details for a session visible to the current tenant role and scope.",
    responses={200: SessionResponseSerializer, 404: OpenApiResponse(description="Session not found in the current tenant scope")},
)

create_session_docs = extend_schema(
    tags=[SESSION_TAG], summary="Create an attendance session",
    request=SessionSerializer,
    responses={201: SessionResponseSerializer, 400: OpenApiResponse(description="Validation error"), 403: OpenApiResponse(description="Access denied or subscription restriction")},
)

update_session_docs = extend_schema(
    tags=[SESSION_TAG], summary="Update an attendance session",
    request=SessionSerializer,
    responses={200: SessionResponseSerializer, 400: OpenApiResponse(description="Validation error"), 403: OpenApiResponse(description="Access denied"), 409: OpenApiResponse(description="Session version or state conflict")},
)

delete_session_docs = extend_schema(
    tags=[SESSION_TAG], summary="Delete an attendance session",
    responses={204: OpenApiResponse(description="Session deleted"), 403: OpenApiResponse(description="Access denied"), 404: OpenApiResponse(description="Session not found")},
)

overview_attendance_docs = extend_schema(
    tags=[SESSION_TAG], summary="Get Attendance overview cards",
    description="Returns session counts, flagged-record count, fixed validation policy, and mean attendance rate across completed, locked, or archived sessions with eligible members.",
    responses={200: AttendanceOverviewResponseSerializer},
    examples=[OpenApiExample("Attendance overview", response_only=True, value={
        "success": True,
        "data": {"total_sessions": 18, "active_sessions": 2, "flagged_attendance_records": 3,
                 "validation_mode": "Strict", "validation_description": "Online · QR validation enforced",
                 "average_attendance_rate": 84.5},
        "message": "Attendance overview retrieved", "errors": None,
    })],
)

attendance_summary_docs = extend_schema(
    tags=[SESSION_TAG], summary="Get a session attendance summary",
    description="Returns the active eligible audience size and checked-in totals for this session.",
    responses={200: AttendanceSummaryResponseSerializer, 404: OpenApiResponse(description="Session not found in the current tenant scope")},
)

attendance_roster_docs = extend_schema(
    tags=[SESSION_TAG], summary="List session attendance records",
    description=("Returns a paginated eligible-member roster. Members without an attendance record are returned as Absent. "
                 "A non-empty correction reason is exposed as a Flagged record and as its notes."),
    parameters=[
        OpenApiParameter("search", str, description="Search member name or member ID."),
        OpenApiParameter("status", str, enum=("present", "late", "flagged", "absent")),
        OpenApiParameter("page", int), OpenApiParameter("page_size", int),
    ], responses={200: AttendanceRosterResponseSerializer, 404: OpenApiResponse(description="Session not found in the current tenant scope")},
)

export_attendance_docs = extend_schema(
    tags=[SESSION_TAG], summary="Export session attendance as CSV",
    description="Downloads all eligible members for the selected session, including absent rows; export is not limited by list pagination.",
    responses={(200, "text/csv"): OpenApiResponse(response=OpenApiTypes.BINARY, description="CSV columns: user_name, id, time, status, method, notes")},
)

session_action_docs = extend_schema(
    tags=[SESSION_TAG], request=SessionActionRequestSerializer,
    responses={200: SessionResponseSerializer, 400: OpenApiResponse(description="Invalid action or session state"), 403: OpenApiResponse(description="Access denied"), 409: OpenApiResponse(description="Session state or version conflict")},
)

schedule_session_docs = extend_schema(
    tags=[SESSION_TAG], summary="Schedule a draft attendance session",
    description=("Performs the optimistic-locking transition DRAFT to SCHEDULED. It validates the authenticated "
                 "tenant and audience scope, session times, active audience state, and overlap rules. Repeating the "
                 "operation returns a controlled 409 response containing the current session snapshot."),
    request=SessionActionRequestSerializer,
    responses={200: SessionResponseSerializer, 400: OpenApiResponse(description="Invalid session schedule"),
               403: OpenApiResponse(description="Audience or unit scope denied"),
               404: OpenApiResponse(description="Session not found in authenticated tenant"),
               409: OpenApiResponse(description="Stale version, overlap, or invalid lifecycle state")},
)

extend_session_docs = extend_schema(
    tags=[SESSION_TAG], summary="Extend a session end time", request=SessionExtendRequestSerializer,
    responses={200: SessionResponseSerializer, 400: OpenApiResponse(description="Invalid end time"), 403: OpenApiResponse(description="Access denied"), 409: OpenApiResponse(description="Version conflict or overlapping session")},
)

late_allowance_docs = extend_schema(
    tags=[SESSION_TAG], summary="Update the session late allowance", request=SessionLateAllowanceRequestSerializer,
    responses={200: SessionResponseSerializer, 400: OpenApiResponse(description="Late allowance must be from 0 to 120 minutes"), 403: OpenApiResponse(description="Access denied"), 409: OpenApiResponse(description="Version conflict or invalid state")},
)

qr_session_docs = extend_schema(
    tags=[SESSION_TAG], summary="Get the session QR token",
    description="Returns the current rotating token and configured refresh interval only while the session is LIVE.",
    responses={200: OpenApiTypes.OBJECT, 403: OpenApiResponse(description="Access denied"),
               409: OpenApiResponse(description="Session is not LIVE")},
)

events_session_docs = extend_schema(
    tags=[SESSION_TAG], summary="Get session events",
    parameters=[OpenApiParameter("cursor", int, required=False)],
    responses={200: OpenApiTypes.OBJECT},
)

checkin_docs = extend_schema(
    tags=[SESSION_TAG], summary="Check in to a session using a QR token",
    responses={201: SessionCorrectionEnvelopeSerializer, 400: OpenApiResponse(description="Invalid QR token"), 409: OpenApiResponse(description="Session is not accepting check-ins")},
)

correct_attendance_docs = extend_schema(
    tags=[SESSION_TAG], summary="Correct an attendance record",
    request=AttendanceCorrectionRequestSerializer,
    responses={200: SessionCorrectionEnvelopeSerializer, 400: OpenApiResponse(description="Validation error"), 403: OpenApiResponse(description="Access denied"), 409: OpenApiResponse(description="Session is archived or version conflict")},
)
