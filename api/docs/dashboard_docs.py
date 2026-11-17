"""Tenant Super Admin dashboard API documentation."""

from drf_spectacular.utils import OpenApiExample, OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import serializers


DASHBOARD_TAG = "Tenant - Dashboard"


class DashboardPeriodSerializer(serializers.Serializer):
    start = serializers.DateTimeField()
    end = serializers.DateTimeField()
    days = serializers.IntegerField()


class DashboardRateMetricSerializer(serializers.Serializer):
    available = serializers.BooleanField()
    value = serializers.FloatField(allow_null=True, help_text="Percentage value.")
    numerator = serializers.IntegerField(allow_null=True)
    denominator = serializers.IntegerField(allow_null=True)
    period = DashboardPeriodSerializer()
    change_vs_previous_period = serializers.FloatField(allow_null=True)
    change_unit = serializers.CharField()
    unavailable_reason = serializers.CharField(allow_null=True)
    definition = serializers.CharField(required=False)
    pending_count = serializers.IntegerField(required=False)
    flagged_duplicate_count = serializers.IntegerField(required=False)


class DashboardSubscriptionSerializer(serializers.Serializer):
    available = serializers.BooleanField()
    status = serializers.CharField(allow_null=True)
    plan_name = serializers.CharField(allow_null=True)


class DashboardSummaryMetricsSerializer(serializers.Serializer):
    subscription = DashboardSubscriptionSerializer()
    invitation_acceptance_rate = DashboardRateMetricSerializer()
    attendance_dispute_rate = DashboardRateMetricSerializer()
    duplicate_attendance_rate = DashboardRateMetricSerializer()
    late_sync_rate = DashboardRateMetricSerializer()
    failed_qr_validation_rate = DashboardRateMetricSerializer()


class DashboardHealthServiceSerializer(serializers.Serializer):
    service = serializers.CharField()
    status = serializers.CharField()
    last_checked = serializers.CharField()


class DashboardHealthSerializer(serializers.Serializer):
    state = serializers.ChoiceField(choices=("healthy", "attention", "critical"))
    summary = serializers.CharField()
    attention_count = serializers.IntegerField()
    unhealthy_services = DashboardHealthServiceSerializer(many=True)


class DashboardAttentionItemSerializer(serializers.Serializer):
    id = serializers.CharField()
    severity = serializers.ChoiceField(choices=("warning", "critical"))
    title = serializers.CharField()
    description = serializers.CharField()
    timestamp = serializers.DateTimeField()
    action_type = serializers.CharField(allow_null=True)
    reference = serializers.JSONField(allow_null=True)


class DashboardAttendancePointSerializer(serializers.Serializer):
    date = serializers.DateField()
    eligible_count = serializers.IntegerField()
    present_count = serializers.IntegerField()
    attendance_rate = serializers.FloatField()


class DashboardUnitPerformanceSerializer(serializers.Serializer):
    unit_id = serializers.IntegerField()
    unit_name = serializers.CharField()
    eligible_count = serializers.IntegerField()
    present_count = serializers.IntegerField()
    attendance_rate = serializers.FloatField()


class DashboardSessionSerializer(serializers.Serializer):
    session_id = serializers.UUIDField()
    name = serializers.CharField()
    unit_name = serializers.CharField()
    audience_name = serializers.CharField()
    start_time = serializers.DateTimeField()
    end_time = serializers.DateTimeField()
    present_count = serializers.IntegerField()
    eligible_count = serializers.IntegerField()
    status = serializers.ChoiceField(choices=("active", "upcoming"))


class DashboardActivityScopeSerializer(serializers.Serializer):
    unit_id = serializers.IntegerField(allow_null=True)
    unit_name = serializers.CharField(allow_null=True)
    audience_id = serializers.IntegerField(allow_null=True)
    audience_name = serializers.CharField(allow_null=True)


class DashboardActivitySerializer(serializers.Serializer):
    log_id = serializers.IntegerField()
    event = serializers.CharField()
    actor = serializers.CharField(allow_null=True)
    target = serializers.CharField(allow_null=True)
    subject_type = serializers.CharField()
    scope = DashboardActivityScopeSerializer()
    timestamp = serializers.DateTimeField()
    outcome = serializers.CharField()
    tone = serializers.CharField(allow_null=True)


class DashboardScopeSerializer(serializers.Serializer):
    type = serializers.ChoiceField(choices=("organization", "unit"))
    organization_id = serializers.IntegerField()
    unit_id = serializers.IntegerField(allow_null=True)


class SuperAdminDashboardDataSerializer(serializers.Serializer):
    scope = DashboardScopeSerializer()
    timezone = serializers.CharField()
    generated_at = serializers.DateTimeField()
    dashboard_period = DashboardPeriodSerializer()
    summary_metrics = DashboardSummaryMetricsSerializer()
    system_health = DashboardHealthSerializer()
    attention_queue = DashboardAttentionItemSerializer(many=True)
    attention_sources = serializers.JSONField()
    attendance_trend = DashboardAttendancePointSerializer(many=True)
    unit_performance = DashboardUnitPerformanceSerializer(many=True)
    sessions = DashboardSessionSerializer(many=True)
    recent_activity = DashboardActivitySerializer(many=True)


class SuperAdminDashboardResponseSerializer(serializers.Serializer):
    success = serializers.BooleanField()
    data = SuperAdminDashboardDataSerializer()
    message = serializers.CharField()
    errors = serializers.JSONField(allow_null=True)


super_admin_dashboard_docs = extend_schema(
    tags=[DASHBOARD_TAG],
    summary="Get the tenant Super Admin dashboard",
    description=(
        "Returns one tenant-scoped aggregation for the Super Admin dashboard. Authentication and an "
        "organization-wide Super Admin role are required. The default scope is the entire resolved tenant. "
        "Use `scope=unit&unit_id=<id>` to apply the same unit filter to every applicable metric and section. "
        "The dashboard period is the latest 30 days and changes compare against the immediately preceding "
        "30 days. Change values are percentage-point differences. Invitation acceptance is accepted invitations "
        "created in the period divided by all invitations created in the period. Duplicate attendance is rejected "
        "ATTENDANCE_ALREADY_RECORDED attempts divided by accepted plus rejected check-ins. Failed QR validation "
        "uses all rejected check-in attempts over accepted plus rejected attempts. Attendance eligibility is the "
        "sum of active audience members for included sessions. Metrics without a persisted domain source return "
        "`available=false` and an explicit reason."
    ),
    parameters=[
        OpenApiParameter(
            "scope", str, enum=("organization", "unit"), default="organization",
            description="Dashboard aggregation scope.",
        ),
        OpenApiParameter(
            "unit_id", int, required=False,
            description="Required when scope=unit. Must belong to the authenticated tenant.",
        ),
    ],
    responses={
        200: SuperAdminDashboardResponseSerializer,
        400: OpenApiResponse(description="Invalid scope or unit ID"),
        401: OpenApiResponse(description="Authentication required"),
        403: OpenApiResponse(description="Organization-wide Super Admin role required"),
    },
    examples=[OpenApiExample(
        "Dashboard response",
        response_only=True,
        value={
            "success": True,
            "data": {
                "scope": {"type": "organization", "organization_id": 12, "unit_id": None},
                "timezone": "UTC",
                "generated_at": "2026-11-14T09:30:00Z",
                "dashboard_period": {"start": "2026-10-15T09:30:00Z", "end": "2026-11-14T09:30:00Z", "days": 30},
                "summary_metrics": {
                    "subscription": {"available": True, "status": "active", "plan_name": "professional"},
                    "invitation_acceptance_rate": {"available": True, "value": 75.0, "numerator": 3, "denominator": 4, "pending_count": 1, "change_vs_previous_period": 5.0, "change_unit": "percentage_points"},
                    "attendance_dispute_rate": {"available": False, "value": None, "numerator": None, "denominator": None},
                    "duplicate_attendance_rate": {"available": True, "value": 1.2, "numerator": 2, "denominator": 167, "flagged_duplicate_count": 2},
                    "late_sync_rate": {"available": False, "value": None},
                    "failed_qr_validation_rate": {"available": True, "value": 2.4, "numerator": 4, "denominator": 169},
                },
                "system_health": {"state": "attention", "summary": "attention_items:1", "attention_count": 1, "unhealthy_services": []},
                "attention_queue": [],
                "attention_sources": {},
                "attendance_trend": [],
                "unit_performance": [],
                "sessions": [],
                "recent_activity": [],
            },
            "message": "Super Admin dashboard retrieved",
            "errors": None,
        },
    )],
)
