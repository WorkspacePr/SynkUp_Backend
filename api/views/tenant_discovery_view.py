from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from api.docs.auth_docs import tenant_discovery_docs
from api.serializers import TenantDiscoverySerializer
from api.services.tenant_discovery_service import (
    build_discovery_response,
    find_organization,
    validate_subdomain,
)
from api.utils.api_errors import error_response
from api.views.base import StandardizedErrorAPIView


class TenantDiscoveryView(StandardizedErrorAPIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "tenant_discovery"

    @tenant_discovery_docs
    def post(self, request):
        serializer = TenantDiscoverySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        subdomain, validation_error = validate_subdomain(
            serializer.validated_data["subdomain"]
        )
        if validation_error:
            return error_response(
                "VALIDATION_ERROR",
                "Validation failed.",
                status_code=status.HTTP_400_BAD_REQUEST,
                details={"subdomain": [validation_error]},
            )

        organization, error_payload = find_organization(subdomain)
        if error_payload:
            status_code = (
                status.HTTP_403_FORBIDDEN
                if error_payload["code"] == "organization_suspended"
                else status.HTTP_404_NOT_FOUND
            )
            return error_response(
                error_payload["code"],
                error_payload["message"],
                status_code=status_code,
            )

        return Response(
            build_discovery_response(organization),
            status=status.HTTP_200_OK,
        )
