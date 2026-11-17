from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from rest_framework.exceptions import PermissionDenied

from ..models import OrganizationSubscription

from ..serializers import (
    OrganizationSubscriptionSerializer,
    CreateSubscriptionSerializer
)
from ..services.subscription_service import (
    get_user_subscription_queryset,
    create_or_update_subscription,
    cancel_subscription,
)
from ..permissions import IsTenantSuperAdmin, PLATFORM_BILLING_ROLES, TENANT_SUPER_ADMIN, user_can_manage_billing, user_has_organization_role, user_has_platform_role
from ..services.audit_service import log_tenant_action
from ..services.platform_audit_service import log_platform_action
from ..services.tenant_context_service import require_tenant_context, validate_tenant_payload_scope
from ..docs.subscription_docs import (
    list_subscriptions_docs,
    retrieve_subscription_docs,
    create_subscription_docs,
    cancel_subscription_docs,
)


class OrganizationSubscriptionViewSet(viewsets.ModelViewSet):

    serializer_class = OrganizationSubscriptionSerializer
    permission_classes = [IsAuthenticated, IsTenantSuperAdmin]
    queryset = OrganizationSubscription.objects.all()

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        require_tenant_context(request)

    def get_queryset(self):
        return get_user_subscription_queryset(self.request.user).filter(
            organization=self.request.organization
        )

    @list_subscriptions_docs
    def list(self, request, *args, **kwargs):
        queryset = self.get_queryset()
        serializer = self.get_serializer(queryset, many=True)
        return Response(serializer.data)

    @create_subscription_docs
    def create(self, request, *args, **kwargs):
        validate_tenant_payload_scope(request)
        serializer = CreateSubscriptionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        result, status_code = create_or_update_subscription(
            request.user,
            request.organization,
            serializer.validated_data['plan_id']
        )
        organization = request.organization
        if organization and status_code in {200, 201} and isinstance(result, dict) and "subscription" in result:
            if user_has_organization_role(request.user, organization, {TENANT_SUPER_ADMIN}):
                log_tenant_action(
                    organization=organization,
                    actor_user=request.user,
                    action=result["message"],
                    action_category="subscription",
                    target_entity_type="organization_subscription",
                    target_entity_id=result["subscription"].pk,
                    target_display=organization.name,
                    result="success",
                    request=request,
                    after_data={"plan": result["subscription"].plan.plan if result["subscription"].plan else None},
                )
            if user_has_platform_role(request.user, PLATFORM_BILLING_ROLES):
                log_platform_action(
                    actor_user=request.user,
                    action=result["message"],
                    action_category="subscription",
                    target_entity_type="organization_subscription",
                    target_entity_id=result["subscription"].pk,
                    target_display=organization.name,
                    organization=organization,
                    result="success",
                    request=request,
                    after_data={"plan": result["subscription"].plan.plan if result["subscription"].plan else None},
                )
        elif organization and status_code == 403:
            log_tenant_action(
                organization=organization,
                actor_user=request.user,
                action="Denied subscription change",
                action_category="subscription",
                target_entity_type="organization_subscription",
                target_display=organization.name,
                result="denied",
                reason=result.get("error") if isinstance(result, dict) else "Access denied",
                request=request,
            )

        if isinstance(result, dict):
            if "subscription" not in result:
                return Response(result, status=status_code)

            output = OrganizationSubscriptionSerializer(result["subscription"])
            return Response(
                {
                    "action": result["action"],
                    "message": result["message"],
                    "subscription": output.data,
                },
                status=status_code
            )

        output = OrganizationSubscriptionSerializer(result)
        return Response(output.data, status=status_code)

    @retrieve_subscription_docs
    def retrieve(self, request, *args, **kwargs):
        subscription = self.get_object()
        if subscription.organization_id != request.organization.organization_id:
            raise PermissionDenied("Subscription does not belong to the resolved organization.")
        serializer = self.get_serializer(subscription)
        return Response(serializer.data)

    @cancel_subscription_docs
    @action(detail=True, methods=['post'])
    def cancel(self, request, pk=None):
        subscription = self.get_object()
        if subscription.organization_id != request.organization.organization_id:
            raise PermissionDenied("Subscription does not belong to the resolved organization.")
        if not user_can_manage_billing(request.user, subscription.organization):
            log_tenant_action(
                organization=subscription.organization,
                actor_user=request.user,
                action="Denied subscription cancellation",
                action_category="subscription",
                target_entity_type="organization_subscription",
                target_entity_id=subscription.pk,
                target_display=subscription.organization.name,
                result="denied",
                reason="Insufficient billing permission",
                request=request,
            )
            raise PermissionDenied("You do not have permission to cancel this subscription.")
        result, status_code = cancel_subscription(subscription)
        if status_code == 200 and user_has_organization_role(request.user, subscription.organization, {TENANT_SUPER_ADMIN}):
            log_tenant_action(
                organization=subscription.organization,
                actor_user=request.user,
                action="Cancelled organization subscription",
                action_category="subscription",
                target_entity_type="organization_subscription",
                target_entity_id=subscription.pk,
                target_display=subscription.organization.name,
                result="success",
                request=request,
                before_data={"status": "active"},
                after_data={"status": subscription.status},
            )
        if status_code == 200 and user_has_platform_role(request.user, PLATFORM_BILLING_ROLES):
            log_platform_action(
                actor_user=request.user,
                action="Cancelled organization subscription from platform admin",
                action_category="subscription",
                target_entity_type="organization_subscription",
                target_entity_id=subscription.pk,
                target_display=subscription.organization.name,
                organization=subscription.organization,
                result="success",
                request=request,
                before_data={"status": "active"},
                after_data={"status": subscription.status},
            )
        return Response(result, status=status_code)
