from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated
from api.permissions import IsTenantSuperAdmin
from rest_framework.response import Response

from ..serializers import OrganizationSubscriptionSerializer
from ..services.subscription_service import (
    get_organization_access,
    get_current_subscription,
)
from ..services.tenant_context_service import require_tenant_context
from ..docs.subscription_docs import (
    organization_access_docs,
    current_subscription_docs,
)


class OrganizationAccessView(APIView):

    permission_classes = [IsAuthenticated, IsTenantSuperAdmin]

    @organization_access_docs
    def get(self, request, organization_id):
        organization = require_tenant_context(request)
        result, status_code = get_organization_access(request.user, organization)
        return Response(result, status=status_code)


class CurrentOrganizationSubscriptionView(APIView):

    permission_classes = [IsAuthenticated, IsTenantSuperAdmin]

    @current_subscription_docs
    def get(self, request, organization_id):
        organization = require_tenant_context(request)
        result, status_code = get_current_subscription(request.user, organization)

        if isinstance(result, dict):
            return Response(result, status=status_code)

        return Response(OrganizationSubscriptionSerializer(result).data)
