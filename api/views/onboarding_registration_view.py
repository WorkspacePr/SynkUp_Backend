from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from api.docs.public_onboarding_docs import (
    registration_check_subdomain_docs,
    registration_create_organization_docs,
    registration_resend_verification_docs,
    registration_send_verification_docs,
    registration_verify_code_docs,
)
from api.serializers import (
    RegistrationVerificationCodeSerializer,
    RegistrationVerificationSendSerializer,
    SystemAdminOrganizationUpsertSerializer,
)
from api.models import OrganizationUsers
from api.services.onboarding_service import get_onboarding_status
from api.services.auth_service import complete_authenticated_login
from api.services.organization_service import create_organization, get_free_trial_plan
from api.services.registration_verification_service import (
    get_subdomain_availability_result,
    resend_registration_verification,
    validate_registration_verification_token,
    send_registration_verification,
    verify_registration_code,
)
from api.utils.api_errors import error_response
from api.views.base import StandardizedErrorAPIView


class RegistrationSubdomainAvailabilityView(StandardizedErrorAPIView):
    permission_classes = [AllowAny]

    @registration_check_subdomain_docs
    def get(self, request):
        subdomain = request.query_params.get("subdomain", "")
        result = get_subdomain_availability_result(subdomain)
        if not result["subdomain"] and result.get("reason") == "invalid_format":
            return Response(result, status=status.HTTP_400_BAD_REQUEST)
        return Response(result, status=status.HTTP_200_OK)


class RegistrationVerificationSendView(StandardizedErrorAPIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "registration_verification_send"

    @registration_send_verification_docs
    def post(self, request):
        serializer = RegistrationVerificationSendSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result, status_code = send_registration_verification(
            email=serializer.validated_data["email"],
            organization_name=serializer.validated_data["organization_name"],
            subdomain=serializer.validated_data["subdomain"],
            request=request,
        )
        if status_code >= 400:
            message = result.get("error") or result.get("message") or "Registration verification could not be sent."
            details = result if "error" not in result else {}
            return error_response(
                "REGISTRATION_VERIFICATION_SEND_FAILED",
                message,
                status_code=status_code,
                details=details,
            )
        return Response(result, status=status_code)


class RegistrationVerificationResendView(StandardizedErrorAPIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "registration_verification_resend"

    @registration_resend_verification_docs
    def post(self, request):
        serializer = RegistrationVerificationSendSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result, status_code = resend_registration_verification(
            email=serializer.validated_data["email"],
            organization_name=serializer.validated_data["organization_name"],
            subdomain=serializer.validated_data["subdomain"],
            request=request,
        )
        if status_code >= 400:
            message = result.get("error") or result.get("message") or "Registration verification could not be resent."
            details = result if "error" not in result else {}
            return error_response(
                "REGISTRATION_VERIFICATION_RESEND_FAILED",
                message,
                status_code=status_code,
                details=details,
            )
        return Response(result, status=status_code)


class RegistrationVerificationCodeView(StandardizedErrorAPIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "registration_verification_verify"

    @registration_verify_code_docs
    def post(self, request):
        serializer = RegistrationVerificationCodeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result, status_code = verify_registration_code(
            email=serializer.validated_data["email"],
            code=serializer.validated_data["code"],
            request=request,
        )
        if status_code >= 400:
            message = result.get("error") or result.get("message") or "Verification failed."
            details = result if "error" not in result else {}
            return error_response(
                "REGISTRATION_VERIFICATION_FAILED",
                message,
                status_code=status_code,
                details=details,
            )
        return Response(result, status=status_code)


class RegistrationCreateOrganizationView(StandardizedErrorAPIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "registration_create_organization"

    @registration_create_organization_docs
    def post(self, request):
        serializer = SystemAdminOrganizationUpsertSerializer(
            data=request.data,
            context={"request": request, "public_registration": True},
        )
        serializer.is_valid(raise_exception=True)

        free_trial_plan = get_free_trial_plan()
        if not free_trial_plan:
            return error_response(
                "FREE_TRIAL_PLAN_NOT_CONFIGURED",
                "Free Trial plan is not configured. Please contact support.",
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                details={"plan": "No active Free Trial plan is available."},
            )

        registration_verification, token_errors, _ = validate_registration_verification_token(
            email=serializer.validated_data.get("email"),
            organization_name=serializer.validated_data.get("name"),
            subdomain=serializer.validated_data.get("subdomain"),
            verification_token=serializer.validated_data.get("verification_token"),
        )
        if token_errors:
            return error_response(
                "REGISTRATION_VERIFICATION_TOKEN_INVALID",
                "Verification token validation failed.",
                status_code=status.HTTP_400_BAD_REQUEST,
                details=token_errors,
            )

        organization = create_organization(
            serializer,
            request.user,
            organization_status="trial",
            registration_verification=registration_verification,
            subscription_status="trial",
            force_plan_obj=free_trial_plan,
        )
        primary_admin = getattr(organization, "_created_primary_admin")
        membership = OrganizationUsers.objects.filter(
            organization=organization,
            user=primary_admin,
        ).select_related("organization", "unit").first()
        auth_result = complete_authenticated_login(
            primary_admin,
            request,
            activity_action="Primary admin auto-signed in after organization registration",
            activity_log_type="registration",
            organization=organization,
            membership=membership,
        )
        onboarding = get_onboarding_status(organization)
        subscription = getattr(organization, "_created_subscription", None)

        return Response(
            {
                "message": "Organization created successfully",
                "organization": {
                    "organization_id": organization.organization_id,
                    "name": organization.name,
                    "subdomain": organization.subdomain,
                    "status": organization.status,
                },
                "onboarding": {
                    "status": onboarding.status,
                    "current_step": onboarding.current_step,
                },
                "subscription": {
                    "plan": getattr(getattr(subscription, "plan", None), "plan", None),
                    "status": getattr(subscription, "status", None),
                    "trial_ends_at": getattr(subscription, "trial_ends_at", None),
                },
                "user": {
                    "user_id": auth_result["user"].user_id,
                    "email": auth_result["user"].email,
                    "first_name": auth_result["user"].first_name,
                    "last_name": auth_result["user"].last_name,
                },
                "tokens": auth_result["tokens"],
            },
            status=status.HTTP_201_CREATED,
        )
