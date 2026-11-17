from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from rest_framework.exceptions import PermissionDenied

from ..models import Billing, Organizations
from ..serializers import BillingSerializer, BillingCreateSerializer
from ..services.subscription_service import (
    get_user_billing_queryset,
    create_billing_record,
    update_billing_record,
    delete_billing_record,
    process_billing_payment,
)
from ..permissions import IsTenantSuperAdmin, user_can_manage_billing
from ..permissions import PLATFORM_BILLING_ROLES, TENANT_SUPER_ADMIN, user_has_organization_role, user_has_platform_role
from ..services.audit_service import log_tenant_action
from ..services.platform_audit_service import log_platform_action
from ..services.tenant_context_service import (
    require_tenant_context,
    validate_tenant_payload_scope,
)
from ..docs.subscription_docs import (
    list_billing_docs,
    retrieve_billing_docs,
    process_payment_docs,
)


class BillingViewSet(viewsets.ModelViewSet):

    serializer_class = BillingSerializer
    permission_classes = [IsAuthenticated, IsTenantSuperAdmin]
    queryset = Billing.objects.all()

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        require_tenant_context(request)

    def get_serializer_class(self):
        if self.action in ['create', 'update', 'partial_update']:
            return BillingCreateSerializer
        return BillingSerializer

    def get_queryset(self):
        return get_user_billing_queryset(self.request.user).filter(
            organization=self.request.organization
        )

    @list_billing_docs
    def list(self, request, *args, **kwargs):
        queryset = self.get_queryset()
        serializer = self.get_serializer(queryset, many=True)
        return Response(serializer.data)

    @retrieve_billing_docs
    def retrieve(self, request, *args, **kwargs):
        billing = self.get_object()
        serializer = self.get_serializer(billing)
        return Response(serializer.data)

    def create(self, request, *args, **kwargs):
        validate_tenant_payload_scope(request)
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        organization = request.organization
        if serializer.validated_data['organization'].organization_id != organization.organization_id:
            raise PermissionDenied("Payload organization does not match resolved tenant context.")
        if not user_can_manage_billing(request.user, organization):
            log_tenant_action(
                organization=organization,
                actor_user=request.user,
                action="Denied billing creation",
                action_category="billing",
                target_entity_type="billing",
                result="denied",
                reason="Insufficient billing permission",
                request=request,
            )
            raise PermissionDenied("You do not have permission to create billing for this organization.")
        billing = create_billing_record(serializer)
        if user_has_organization_role(request.user, organization, {TENANT_SUPER_ADMIN}):
            log_tenant_action(
                organization=organization,
                actor_user=request.user,
                action="Created billing record",
                action_category="billing",
                target_entity_type="billing",
                target_entity_id=billing.billing_id,
                target_display=organization.name,
                result="success",
                request=request,
                after_data={"payment_status": billing.payment_status, "billing_cycle": billing.billing_cycle},
            )
        if user_has_platform_role(request.user, PLATFORM_BILLING_ROLES):
            log_platform_action(
                actor_user=request.user,
                action="Created billing record from platform admin",
                action_category="billing",
                target_entity_type="billing",
                target_entity_id=billing.billing_id,
                target_display=organization.name,
                organization=organization,
                result="success",
                request=request,
                after_data={"payment_status": billing.payment_status, "billing_cycle": billing.billing_cycle},
            )
        return Response(
            BillingSerializer(billing).data,
            status=status.HTTP_201_CREATED
        )

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop('partial', False)
        billing = self.get_object()
        if billing.organization_id != request.organization.organization_id:
            raise PermissionDenied("Billing record does not belong to the resolved organization.")
        serializer = self.get_serializer(
            billing,
            data=request.data,
            partial=partial
        )
        serializer.is_valid(raise_exception=True)
        validate_tenant_payload_scope(request)
        organization = serializer.validated_data.get('organization', billing.organization)
        if not user_can_manage_billing(request.user, organization):
            log_tenant_action(
                organization=organization,
                actor_user=request.user,
                action="Denied billing update",
                action_category="billing",
                target_entity_type="billing",
                target_entity_id=billing.billing_id,
                target_display=organization.name,
                result="denied",
                reason="Insufficient billing permission",
                request=request,
            )
            raise PermissionDenied("You do not have permission to update billing for this organization.")
        before_data = {"payment_status": billing.payment_status, "billing_cycle": billing.billing_cycle}
        billing = update_billing_record(serializer)
        if user_has_organization_role(request.user, organization, {TENANT_SUPER_ADMIN}):
            log_tenant_action(
                organization=organization,
                actor_user=request.user,
                action="Updated billing record",
                action_category="billing",
                target_entity_type="billing",
                target_entity_id=billing.billing_id,
                target_display=organization.name,
                result="success",
                request=request,
                before_data=before_data,
                after_data={"payment_status": billing.payment_status, "billing_cycle": billing.billing_cycle},
            )
        if user_has_platform_role(request.user, PLATFORM_BILLING_ROLES):
            log_platform_action(
                actor_user=request.user,
                action="Updated billing record from platform admin",
                action_category="billing",
                target_entity_type="billing",
                target_entity_id=billing.billing_id,
                target_display=organization.name,
                organization=organization,
                result="success",
                request=request,
                before_data=before_data,
                after_data={"payment_status": billing.payment_status, "billing_cycle": billing.billing_cycle},
            )
        return Response(BillingSerializer(billing).data)

    def destroy(self, request, *args, **kwargs):
        billing = self.get_object()
        if billing.organization_id != request.organization.organization_id:
            raise PermissionDenied("Billing record does not belong to the resolved organization.")
        if not user_can_manage_billing(request.user, billing.organization):
            log_tenant_action(
                organization=billing.organization,
                actor_user=request.user,
                action="Denied billing deletion",
                action_category="billing",
                target_entity_type="billing",
                target_entity_id=billing.billing_id,
                target_display=billing.organization.name,
                result="denied",
                reason="Insufficient billing permission",
                request=request,
            )
            raise PermissionDenied("You do not have permission to delete billing for this organization.")
        if user_has_organization_role(request.user, billing.organization, {TENANT_SUPER_ADMIN}):
            log_tenant_action(
                organization=billing.organization,
                actor_user=request.user,
                action="Deleted billing record",
                action_category="billing",
                target_entity_type="billing",
                target_entity_id=billing.billing_id,
                target_display=billing.organization.name,
                result="success",
                request=request,
                before_data={"payment_status": billing.payment_status, "billing_cycle": billing.billing_cycle},
            )
        if user_has_platform_role(request.user, PLATFORM_BILLING_ROLES):
            log_platform_action(
                actor_user=request.user,
                action="Deleted billing record from platform admin",
                action_category="billing",
                target_entity_type="billing",
                target_entity_id=billing.billing_id,
                target_display=billing.organization.name,
                organization=billing.organization,
                result="success",
                request=request,
                before_data={"payment_status": billing.payment_status, "billing_cycle": billing.billing_cycle},
            )
        delete_billing_record(billing)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @process_payment_docs
    @action(detail=True, methods=['post'])
    def process_payment(self, request, pk=None):
        billing = self.get_object()
        if billing.organization_id != request.organization.organization_id:
            raise PermissionDenied("Billing record does not belong to the resolved organization.")
        if not user_can_manage_billing(request.user, billing.organization):
            log_tenant_action(
                organization=billing.organization,
                actor_user=request.user,
                action="Denied billing payment processing",
                action_category="billing",
                target_entity_type="billing",
                target_entity_id=billing.billing_id,
                target_display=billing.organization.name,
                result="denied",
                reason="Insufficient billing permission",
                request=request,
            )
            raise PermissionDenied("You do not have permission to process payments for this organization.")
        before_data = {"payment_status": billing.payment_status, "payment_method": billing.payment_method}
        result, status_code = process_billing_payment(
            billing,
            request.data.get('payment_method')
        )
        if status_code == status.HTTP_200_OK and user_has_organization_role(request.user, billing.organization, {TENANT_SUPER_ADMIN}):
            log_tenant_action(
                organization=billing.organization,
                actor_user=request.user,
                action="Processed billing payment",
                action_category="billing",
                target_entity_type="billing",
                target_entity_id=billing.billing_id,
                target_display=billing.organization.name,
                result="success",
                request=request,
                before_data=before_data,
                after_data={"payment_status": billing.payment_status, "payment_method": billing.payment_method},
            )
        if status_code == status.HTTP_200_OK and user_has_platform_role(request.user, PLATFORM_BILLING_ROLES):
            log_platform_action(
                actor_user=request.user,
                action="Processed billing payment from platform admin",
                action_category="billing",
                target_entity_type="billing",
                target_entity_id=billing.billing_id,
                target_display=billing.organization.name,
                organization=billing.organization,
                result="success",
                request=request,
                before_data=before_data,
                after_data={"payment_status": billing.payment_status, "payment_method": billing.payment_method},
            )

        payload = {
            **result,
            'billing': BillingSerializer(billing).data
        }
        return Response(payload, status=status_code)
