from drf_spectacular.utils import OpenApiExample, OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import serializers

from api.serializers import (
    ReferenceCategorySerializer,
    ReferenceItemSerializer,
    RegistrationVerificationCodeSerializer,
    RegistrationVerificationSendSerializer,
    SystemAdminOrganizationUpsertSerializer,
)


class ReferenceDataCategoryResponse(serializers.Serializer):
    category = ReferenceCategorySerializer()
    items = ReferenceItemSerializer(many=True)


class ReferenceDataListResponse(serializers.Serializer):
    organization_type = ReferenceItemSerializer(many=True)
    industry_sector = ReferenceItemSerializer(many=True)
    attendance_identifier = ReferenceItemSerializer(many=True)
    unit_type = ReferenceItemSerializer(many=True)
    audience_type = ReferenceItemSerializer(many=True)
    country = ReferenceItemSerializer(many=True)
    timezone = ReferenceItemSerializer(many=True)


class RegistrationSubdomainCheckResponse(serializers.Serializer):
    subdomain = serializers.CharField()
    available = serializers.BooleanField()
    reason = serializers.CharField(required=False)
    message = serializers.CharField()
    suggestions = serializers.ListField(child=serializers.CharField())


class RegistrationVerificationSuccessResponse(serializers.Serializer):
    message = serializers.CharField()


class RegistrationVerificationCodeResponse(serializers.Serializer):
    message = serializers.CharField()
    verification_token = serializers.CharField()
    expires_in_seconds = serializers.IntegerField()


class RegistrationCreateOrganizationResponse(serializers.Serializer):
    message = serializers.CharField()
    organization = serializers.JSONField()
    onboarding = serializers.JSONField()
    subscription = serializers.JSONField()
    user = serializers.JSONField()
    tokens = serializers.JSONField()


reference_data_list_docs = extend_schema(
    tags=["Reference Data"],
    operation_id="reference_data_list",
    summary="Get public onboarding reference data",
    description="Returns active platform-managed dropdown options for onboarding and registration forms.",
    responses={200: ReferenceDataListResponse},
)


reference_data_category_docs = extend_schema(
    tags=["Reference Data"],
    operation_id="reference_data_category_detail",
    summary="Get one public onboarding reference data category",
    description="Returns a single reference data category and its active items for public onboarding forms.",
    responses={
        200: ReferenceDataCategoryResponse,
        404: OpenApiResponse(description="Reference category not found"),
    },
)


registration_check_subdomain_docs = extend_schema(
    tags=["Public Onboarding"],
    summary="Check subdomain availability",
    description="Checks whether a proposed organization subdomain is available and returns alternatives when it is not.",
    parameters=[
        OpenApiParameter(
            name="subdomain",
            required=True,
            type=str,
            location=OpenApiParameter.QUERY,
            description="Preferred organization subdomain.",
        ),
    ],
    responses={
        200: RegistrationSubdomainCheckResponse,
        400: RegistrationSubdomainCheckResponse,
    },
    examples=[
        OpenApiExample(
            "Available Subdomain",
            response_only=True,
            value={
                "subdomain": "acme",
                "available": True,
                "message": "Subdomain is available.",
                "suggestions": [],
            },
        ),
        OpenApiExample(
            "Taken Subdomain",
            response_only=True,
            value={
                "subdomain": "acme",
                "available": False,
                "reason": "taken",
                "message": "This subdomain is already taken.",
                "suggestions": ["acme-hq", "acme-app", "acme-2026"],
            },
        ),
    ],
)


registration_send_verification_docs = extend_schema(
    tags=["Public Onboarding"],
    summary="Send organization registration verification code",
    description="Sends the first verification code required to continue the public organization registration flow.",
    request=RegistrationVerificationSendSerializer,
    responses={
        200: RegistrationVerificationSuccessResponse,
        400: OpenApiResponse(description="Validation failed"),
        429: OpenApiResponse(description="Resend rate limit hit"),
    },
)


registration_resend_verification_docs = extend_schema(
    tags=["Public Onboarding"],
    summary="Resend organization registration verification code",
    description="Resends the registration verification code using the same branded OTP email format as the initial send.",
    request=RegistrationVerificationSendSerializer,
    responses={
        200: RegistrationVerificationSuccessResponse,
        400: OpenApiResponse(description="Validation failed"),
        429: OpenApiResponse(description="Resend rate limit hit"),
    },
)


registration_verify_code_docs = extend_schema(
    tags=["Public Onboarding"],
    summary="Verify organization registration code",
    description="Validates the submitted registration verification code and returns a verification token for organization creation.",
    request=RegistrationVerificationCodeSerializer,
    responses={
        200: RegistrationVerificationCodeResponse,
        400: OpenApiResponse(description="Invalid or expired verification code"),
    },
)


registration_create_organization_docs = extend_schema(
    tags=["Public Onboarding"],
    summary="Create organization from public onboarding flow",
    description=(
        "Creates the organization, primary admin, tenant RBAC, Free Trial subscription, modules, "
        "and onboarding state after a valid verification token is supplied. "
        "Paid plan selection is not available during public onboarding."
    ),
    request=SystemAdminOrganizationUpsertSerializer,
    responses={
        201: RegistrationCreateOrganizationResponse,
        400: OpenApiResponse(description="Verification token or payload validation failed"),
    },
)
