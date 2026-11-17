from urllib.parse import urlparse

from django.db import transaction
from django.http import HttpResponseRedirect
from rest_framework import status
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from api.models import Invoice, OrganizationPaymentMethod
from api.permissions import IsTenantSuperAdmin, TENANT_SUPER_ADMIN, user_has_organization_role
from api.services.audit_service import log_tenant_action
from api.services.subscription_billing_service import (
    get_subscription_overview, list_catalog, process_webhook, request_cycle_change,
    request_plan_change, setup_payment_method,
)
from api.services.subscription_provider import BillingProviderError, get_billing_provider
from api.services.tenant_context_service import require_tenant_context
from api.subscription_serializers import BillingCycleChangeSerializer, InvoiceSerializer, PaymentMethodSetupSerializer, PlanChangeSerializer
from api.docs.subscription_docs import (
    billing_webhook_docs, invoice_download_docs, invoice_list_docs, payment_method_docs,
    payment_method_setup_docs, subscription_billing_cycle_docs, subscription_overview_docs,
    subscription_plan_catalog_docs, subscription_plan_change_docs,
)


class SubscriptionSuperAdminView(APIView):
    permission_classes = [IsAuthenticated, IsTenantSuperAdmin]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        organization = require_tenant_context(request)
        if not user_has_organization_role(request.user, organization, {TENANT_SUPER_ADMIN}):
            log_tenant_action(
                organization=organization, actor_user=request.user,
                action='Denied subscription access', action_category='billing',
                target_entity_type='organization_subscription', result='denied',
                reason='Super Admin role required', request=request,
            )
            raise PermissionDenied('Only tenant Super Admins can access subscription and billing data.')


class SubscriptionOverviewView(SubscriptionSuperAdminView):
    @subscription_overview_docs
    def get(self, request):
        return Response(get_subscription_overview(request.organization))


class SubscriptionPlanCatalogView(SubscriptionSuperAdminView):
    @subscription_plan_catalog_docs
    def get(self, request):
        return Response({'results': list_catalog()})


class SubscriptionPlanChangeView(SubscriptionSuperAdminView):
    @subscription_plan_change_docs
    @transaction.atomic
    def post(self, request):
        serializer = PlanChangeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        subscription = request_plan_change(request.organization, serializer.validated_data['plan'])
        log_tenant_action(
            organization=request.organization, actor_user=request.user,
            action='Requested subscription plan change', action_category='billing',
            target_entity_type='organization_subscription', target_entity_id=subscription.pk,
            request=request, after_data={'pending_plan': subscription.pending_plan_id},
        )
        return Response(get_subscription_overview(request.organization), status=status.HTTP_202_ACCEPTED)


class SubscriptionBillingCycleView(SubscriptionSuperAdminView):
    @subscription_billing_cycle_docs
    @transaction.atomic
    def post(self, request):
        serializer = BillingCycleChangeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        subscription = request_cycle_change(request.organization, serializer.validated_data['billing_cycle'])
        log_tenant_action(
            organization=request.organization, actor_user=request.user,
            action='Requested subscription billing-cycle change', action_category='billing',
            target_entity_type='organization_subscription', target_entity_id=subscription.pk,
            request=request, after_data={'pending_billing_cycle': subscription.pending_billing_cycle},
        )
        return Response(get_subscription_overview(request.organization), status=status.HTTP_202_ACCEPTED)


class PaymentMethodSetupView(SubscriptionSuperAdminView):
    @payment_method_setup_docs
    def post(self, request):
        serializer = PaymentMethodSetupSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = setup_payment_method(request.organization, serializer.validated_data.get('return_url'))
        log_tenant_action(
            organization=request.organization, actor_user=request.user,
            action='Started payment-method setup', action_category='billing',
            target_entity_type='payment_method', request=request,
            metadata={'provider': result['provider'], 'setup_id': result['setup_id']},
        )
        return Response(result, status=status.HTTP_201_CREATED)


class PaymentMethodView(SubscriptionSuperAdminView):
    @payment_method_docs
    def get(self, request):
        payment_method = OrganizationPaymentMethod.objects.filter(organization=request.organization).first()
        if not payment_method:
            return Response({'payment_method': None})
        return Response({'payment_method': {
            'provider': payment_method.provider,
            'brand': payment_method.brand,
            'last4': payment_method.last4,
            'expiry_month': payment_method.expiry_month,
            'expiry_year': payment_method.expiry_year,
            'is_default': payment_method.is_default,
            'updated_at': payment_method.updated_at,
        }})


class InvoicePagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = 'page_size'
    max_page_size = 100


class InvoiceListView(SubscriptionSuperAdminView):
    @invoice_list_docs
    def get(self, request):
        queryset = Invoice.objects.filter(organization=request.organization)
        paginator = InvoicePagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(InvoiceSerializer(page, many=True).data)


class InvoiceDownloadView(SubscriptionSuperAdminView):
    @invoice_download_docs
    def get(self, request, invoice_id):
        invoice = Invoice.objects.filter(invoice_id=invoice_id, organization=request.organization).first()
        if not invoice:
            raise NotFound('Invoice not found.')
        download_url = get_billing_provider().invoice_download_url(invoice)
        if not download_url or urlparse(download_url).scheme != 'https':
            raise NotFound('Invoice download is not available.')
        log_tenant_action(
            organization=request.organization, actor_user=request.user,
            action='Downloaded invoice', action_category='billing',
            target_entity_type='invoice', target_entity_id=invoice.invoice_id,
            target_display=invoice.number, request=request,
        )
        return HttpResponseRedirect(download_url)


class BillingWebhookView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    @billing_webhook_docs
    def post(self, request):
        try:
            event, processed = process_webhook(
                request.body, request.headers.get('X-Billing-Signature'),
            )
        except BillingProviderError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        organization_id = (event.payload.get('data') or {}).get('organization_id')
        if organization_id:
            from api.models import Organizations
            organization = Organizations.objects.filter(pk=organization_id).first()
            if organization:
                log_tenant_action(
                    organization=organization, action='Processed billing webhook',
                    action_category='billing', target_entity_type='billing_webhook_event',
                    target_entity_id=event.pk, result='success',
                    metadata={'provider_event_id': event.provider_event_id, 'event_type': event.event_type, 'processed': processed},
                )
        return Response({'received': True, 'processed': processed})
