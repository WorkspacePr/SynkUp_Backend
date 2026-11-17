"""OpenAPI contract for the tenant Unit Admin dashboard."""

from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import serializers


DASHBOARD_TAG = "Tenant - Dashboard"


class UnitOptionSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()


class UnitDashboardScopeSerializer(serializers.Serializer):
    tenant_id = serializers.IntegerField()
    tenant_name = serializers.CharField()
    unit_id = serializers.IntegerField(allow_null=True)
    unit_name = serializers.CharField(allow_null=True)
    is_aggregate = serializers.BooleanField()
    accessible_units = UnitOptionSerializer(many=True)


class UnitDashboardPeriodSerializer(serializers.Serializer):
    current_start = serializers.DateField()
    current_end = serializers.DateField()
    previous_start = serializers.DateField()
    previous_end = serializers.DateField()
    days = serializers.IntegerField()


class UnitDashboardSummarySerializer(serializers.Serializer):
    total_audiences = serializers.IntegerField()
    total_members = serializers.IntegerField(help_text="Distinct active users across accessible audiences.")
    active_sessions = serializers.IntegerField()
    upcoming_sessions = serializers.IntegerField()
    completed_sessions = serializers.IntegerField()
    attendance_rate = serializers.FloatField()


class AttendanceComparisonSerializer(serializers.Serializer):
    previous_rate = serializers.FloatField()
    change = serializers.FloatField(help_text="Percentage-point difference.")
    direction = serializers.ChoiceField(choices=("up", "down", "flat"))


class UnitDashboardAttendanceSerializer(serializers.Serializer):
    present = serializers.IntegerField()
    late = serializers.IntegerField()
    absent = serializers.IntegerField()
    excused = serializers.IntegerField(help_text="Always zero until an excused attendance status exists.")
    total_expected = serializers.IntegerField()
    rate = serializers.FloatField(help_text="(present + late) / total_expected × 100.")
    comparison = AttendanceComparisonSerializer()


class UnitDashboardSessionSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()
    audience_id = serializers.IntegerField()
    audience_name = serializers.CharField()
    unit_id = serializers.IntegerField()
    unit_name = serializers.CharField()
    starts_at = serializers.DateTimeField()
    ends_at = serializers.DateTimeField()
    status = serializers.CharField()
    expected_count = serializers.IntegerField()
    present_count = serializers.IntegerField()
    late_count = serializers.IntegerField()
    absent_count = serializers.IntegerField()
    attendance_rate = serializers.FloatField()


class UnitDashboardSessionActivitySerializer(serializers.Serializer):
    active = serializers.IntegerField()
    upcoming = serializers.IntegerField()
    completed = serializers.IntegerField()
    cancelled = serializers.IntegerField()
    recent_sessions = UnitDashboardSessionSerializer(many=True)


class UnitDashboardAudienceSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    audience_type = serializers.CharField()
    unit_id = serializers.IntegerField()
    unit_name = serializers.CharField()
    expected_members = serializers.IntegerField(allow_null=True)
    member_count = serializers.IntegerField()
    upcoming_sessions = serializers.IntegerField()
    last_session_at = serializers.DateTimeField(allow_null=True)
    last_attendance_rate = serializers.FloatField(allow_null=True)


class UnitDashboardAudiencesSerializer(serializers.Serializer):
    total = serializers.IntegerField()
    active = serializers.IntegerField()
    inactive = serializers.IntegerField()
    items = UnitDashboardAudienceSerializer(many=True)


class UnitDashboardTrendSerializer(serializers.Serializer):
    period = serializers.DateField()
    label = serializers.CharField()
    present = serializers.IntegerField()
    late = serializers.IntegerField()
    absent = serializers.IntegerField()
    rate = serializers.FloatField()


class UnitDashboardAttentionSerializer(serializers.Serializer):
    id = serializers.CharField()
    type = serializers.CharField()
    severity = serializers.ChoiceField(choices=("warning", "critical"))
    title = serializers.CharField()
    description = serializers.CharField()
    unit_id = serializers.IntegerField()
    audience_id = serializers.IntegerField(allow_null=True)
    session_id = serializers.UUIDField(allow_null=True)
    occurred_at = serializers.DateTimeField()
    action_url = serializers.CharField(allow_null=True)


class UnitDashboardActivitySerializer(serializers.Serializer):
    id = serializers.CharField()
    type = serializers.CharField()
    title = serializers.CharField()
    description = serializers.CharField(allow_null=True)
    actor_name = serializers.CharField(allow_null=True)
    unit_id = serializers.IntegerField()
    audience_id = serializers.IntegerField(allow_null=True)
    session_id = serializers.UUIDField(allow_null=True)
    occurred_at = serializers.DateTimeField()


class UnitAdminDashboardResponseSerializer(serializers.Serializer):
    generated_at = serializers.DateTimeField()
    timezone = serializers.CharField()
    reporting_period = UnitDashboardPeriodSerializer()
    scope = UnitDashboardScopeSerializer()
    summary = UnitDashboardSummarySerializer()
    attendance = UnitDashboardAttendanceSerializer()
    session_activity = UnitDashboardSessionActivitySerializer()
    audiences = UnitDashboardAudiencesSerializer()
    attendance_trend = UnitDashboardTrendSerializer(many=True)
    attention_required = UnitDashboardAttentionSerializer(many=True)
    recent_activity = UnitDashboardActivitySerializer(many=True)


class UnitAdminDashboardEnvelopeSerializer(serializers.Serializer):
    success = serializers.BooleanField()
    data = UnitAdminDashboardResponseSerializer()
    message = serializers.CharField()
    errors = serializers.JSONField(allow_null=True)


unit_admin_dashboard_docs = extend_schema(
    tags=[DASHBOARD_TAG],
    summary="Get the tenant Unit Admin dashboard",
    description=(
        "Returns one dashboard aggregation scoped to the authenticated tenant and the caller's assigned units. "
        "Unit Admin and Super Admin roles are allowed. With no unit_id, one or multiple accessible units are "
        "aggregated; unit_id restricts every section to that accessible unit. The current reporting period is "
        "the latest 30 calendar days including today, the comparison period is the preceding 30 days, and the "
        "trend contains seven calendar days. Attendance includes completed, locked, and archived sessions, excludes "
        "cancelled sessions, and treats PRESENT plus LATE as attended. Percentages are rounded to one decimal place. "
        "Low-attendance attention items use UNIT_DASHBOARD_LOW_ATTENDANCE_THRESHOLD, defaulting to 60%."
    ),
    parameters=[OpenApiParameter(
        "unit_id",
        int,
        required=False,
        description="Optional unit primary key. It must belong to the active tenant and caller's accessible scope.",
    )],
    responses={
        200: UnitAdminDashboardEnvelopeSerializer,
        400: OpenApiResponse(description="Malformed unit_id"),
        401: OpenApiResponse(description="Authentication required"),
        403: OpenApiResponse(description="Role or requested-unit access denied"),
        404: OpenApiResponse(description="Unit does not exist in the active tenant"),
    },
)
