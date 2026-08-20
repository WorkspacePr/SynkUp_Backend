"""Tenant Report API documentation using drf-spectacular."""
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import serializers

from api.serializers import ReportRequestSerializer


REPORT_TAG = "Tenant - Reports"
REPORT_ID_PARAMETER = OpenApiParameter(
    "id", int, location=OpenApiParameter.PATH,
    description="Tenant report ID (`Reports.report_id`).",
)


class ReportActorSerializer(serializers.Serializer):
    user_id = serializers.IntegerField()
    username = serializers.CharField()


class ReportResourceSerializer(serializers.Serializer):
    report_id = serializers.IntegerField()
    name = serializers.CharField()
    report_type = serializers.ChoiceField(choices=["attendance_summary", "user_roster", "audience_report", "unit_overview"])
    scope = serializers.ChoiceField(choices=["organization", "unit", "audience"])
    unit = serializers.IntegerField(allow_null=True)
    unit_name = serializers.CharField(allow_null=True)
    audience = serializers.IntegerField(allow_null=True)
    audience_name = serializers.CharField(allow_null=True)
    filters = serializers.JSONField()
    requested_format = serializers.ChoiceField(choices=["csv"])
    status = serializers.ChoiceField(choices=["generating", "ready", "failed", "expired"])
    file_name = serializers.CharField(allow_null=True)
    expires_at = serializers.DateTimeField(allow_null=True)
    completed_at = serializers.DateTimeField(allow_null=True)
    created_at = serializers.DateTimeField()
    generated_by = serializers.IntegerField()
    generated_by_username = serializers.CharField()
    safe_failure_message = serializers.CharField(allow_null=True)
    download_url = serializers.URLField(allow_null=True, required=False)
    download_eligible = serializers.BooleanField(required=False)


class PaginatedReportListResponseSerializer(serializers.Serializer):
    count = serializers.IntegerField()
    next = serializers.URLField(allow_null=True)
    previous = serializers.URLField(allow_null=True)
    results = ReportResourceSerializer(many=True)


class ReportExpiredResponseSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=["expired"])
    message = serializers.CharField()


REPORT_FILTER_PARAMETERS = [
    OpenApiParameter("search", str, description="Search report name or report type."),
    OpenApiParameter("report_type", str, enum=["attendance_summary", "user_roster", "audience_report", "unit_overview"]),
    OpenApiParameter("status", str, enum=["generating", "ready", "failed", "expired"]),
    OpenApiParameter("generated_after", str, description="Include reports requested on or after this ISO date."),
    OpenApiParameter("generated_before", str, description="Include reports requested on or before this ISO date."),
    OpenApiParameter("generated_by", int, description="Super Admin only: filter by requesting user."),
    OpenApiParameter("ordering", str, enum=["created_at", "-created_at", "name", "-name", "report_type", "-report_type", "status", "-status"]),
    OpenApiParameter("page", int), OpenApiParameter("page_size", int),
]

list_reports_docs = extend_schema(
    tags=[REPORT_TAG], summary="List tenant reports",
    description="Returns paginated tenant report history. Non-Super Admins only see reports they requested.",
    # DRF applies the project's page-number envelope around this serializer.
    # Supplying an already-paginated serializer would render a nested `results` schema.
    parameters=REPORT_FILTER_PARAMETERS, responses={200: ReportResourceSerializer, 403: OpenApiResponse(description="Access denied")},
)
create_report_docs = extend_schema(
    tags=[REPORT_TAG], summary="Request tenant report generation",
    description=("Creates a persistent report request with status `generating` and queues work for the report worker. "
                 "CSV generation never runs in the request/response cycle. The organization is resolved only from tenant context."),
    request=ReportRequestSerializer, responses={201: ReportResourceSerializer, 400: OpenApiResponse(description="Validation error"), 403: OpenApiResponse(description="Access denied or selected scope is outside role assignment")},
)
retrieve_report_docs = extend_schema(tags=[REPORT_TAG], summary="Retrieve tenant report", parameters=[REPORT_ID_PARAMETER], responses={200: ReportResourceSerializer, 404: OpenApiResponse(description="Report not found")})
regenerate_report_docs = extend_schema(tags=[REPORT_TAG], summary="Regenerate failed or expired report", description="Preserves the original request metadata, creates a queued generation job, and records the actor in the tenant audit log.", parameters=[REPORT_ID_PARAMETER], request=None, responses={200: ReportResourceSerializer, 400: OpenApiResponse(description="Report is not failed or expired"), 403: OpenApiResponse(description="Access denied"), 404: OpenApiResponse(description="Report not found")})
download_report_docs = extend_schema(tags=[REPORT_TAG], summary="Download ready tenant report", description="Requires the short-lived signed token returned as `download_url`, the generating user, and the same tenant context. The response is a CSV attachment.", parameters=[REPORT_ID_PARAMETER, OpenApiParameter("token", str, required=True)], responses={200: OpenApiResponse(description="CSV attachment"), 403: OpenApiResponse(description="Invalid, expired, or unauthorized download link"), 404: OpenApiResponse(description="Report not found"), 410: ReportExpiredResponseSerializer})
