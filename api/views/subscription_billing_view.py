from urllib.parse import urlparse

from django.db import transaction
from django.http import HttpResponse
import requests
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework import status
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from api.models import Invoice, OrganizationPaymentMethod, OrganizationUsers, PaystackCheckout
from api.models import PaymentMethodSetupAttempt
from api.services.payment_method_setup_service import start_payment_method_setup, get_setup_status
from api.services.paystack_service import start_checkout, verify_checkout, receive_webhook
from api.services.invoice_pdf_service import render_subscription_invoice
from rest_framework.exceptions import ValidationError
from api.permissions import IsTenantSuperAdmin, TENANT_SUPER_ADMIN, user_has_organization_role, user_can_manage_billing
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
        if request.method not in {'GET', 'HEAD', 'OPTIONS'} and not user_can_manage_billing(request.user, organization):
            raise PermissionDenied('Only the primary billing Super Admin can change billing.')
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


class PaystackCheckoutView(SubscriptionSuperAdminView):
    @extend_schema(request=inline_serializer('PaystackCheckoutRequest', fields={
        'plan_id': serializers.CharField(), 'billing_cycle': serializers.ChoiceField(choices=['monthly', 'annual'])}),
        responses={200: inline_serializer('PaystackCheckoutResponse', fields={
            'authorization_url': serializers.URLField(), 'reference': serializers.CharField()})}, tags=['Subscription'])
    def post(self, request):
        if not OrganizationUsers.objects.filter(organization=request.organization, user=request.user,
                is_primary_admin=True, is_active=True, membership_status='active').exists():
            raise PermissionDenied('Only the primary billing Super Admin can start checkout.')
        return Response(start_checkout(request.organization, request.user,
                        request.data.get('plan_id'), request.data.get('billing_cycle')))


class PaystackVerifyView(SubscriptionSuperAdminView):
    @extend_schema(request=inline_serializer('PaystackVerifyRequest', fields={'reference': serializers.CharField()}),
        responses={200: inline_serializer('PaystackVerifyResponse', fields={
            'status': serializers.ChoiceField(choices=['success', 'pending', 'failed']),
            'subscription': serializers.JSONField(allow_null=True)})}, tags=['Subscription'])
    def post(self, request):
        if not OrganizationUsers.objects.filter(organization=request.organization, user=request.user,
                is_primary_admin=True, is_active=True, membership_status='active').exists():
            raise PermissionDenied('Only the primary billing Super Admin can verify checkout.')
        reference = request.data.get('reference')
        checkout = PaystackCheckout.objects.filter(reference=reference, organization=request.organization).first()
        if not checkout:
            raise NotFound('Checkout not found.')
        return Response(verify_checkout(checkout))


class PaystackWebhookView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    @extend_schema(request=None, responses={200: inline_serializer('PaystackWebhookAcknowledgement', fields={
        'received': serializers.BooleanField()})}, tags=['Subscription'])
    def post(self, request):
        receive_webhook(request.body, request.headers.get('Paystack-Signature') or request.headers.get('x-paystack-signature'))
        return Response({'received': True})


class SubscriptionPlanCatalogView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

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
        from django.conf import settings
        if settings.PAYSTACK_SECRET_KEY:
            if not OrganizationUsers.objects.filter(organization=request.organization, user=request.user,
                    is_primary_admin=True, is_active=True, membership_status='active').exists():
                raise PermissionDenied('Only the primary billing Super Admin can change the payment method.')
            serializer = PaymentMethodSetupSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            result = start_payment_method_setup(request.organization, request.user, serializer.validated_data.get('return_url'))
            return Response(result, status=status.HTTP_201_CREATED)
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


class PaymentMethodSetupStatusView(SubscriptionSuperAdminView):
    @extend_schema(responses={200: inline_serializer('PaymentMethodSetupStatusResponse', fields={
        'status': serializers.ChoiceField(choices=['pending', 'success', 'failed']),
        'payment_method': serializers.JSONField(allow_null=True),
    })}, tags=['Subscription'])
    def get(self, request, setup_id):
        if not OrganizationUsers.objects.filter(organization=request.organization, user=request.user,
                is_primary_admin=True, is_active=True, membership_status='active').exists():
            raise PermissionDenied('Only the primary billing Super Admin can inspect payment setup.')
        attempt = PaymentMethodSetupAttempt.objects.select_related('subscription__plan').filter(
            pk=setup_id, organization=request.organization).first()
        if not attempt:
            raise NotFound('Payment-method setup not found.')
        return Response(get_setup_status(attempt))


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
        parsed = urlparse(download_url or '')
        if parsed.scheme == 'https' and parsed.hostname in {'paystack.com', 'www.paystack.com', 'receipt.paystack.com'}:
            try:
                upstream = requests.get(download_url, timeout=10, allow_redirects=False)
                upstream.raise_for_status()
            except requests.RequestException:
                raise NotFound('Invoice is temporarily unavailable.')
            content_type = upstream.headers.get('Content-Type', '').split(';')[0]
            if content_type != 'application/pdf' or len(upstream.content) > 10_000_000:
                raise NotFound('Invoice PDF is not available.')
            pdf = upstream.content
        elif invoice.provider == 'paystack' and invoice.status == 'paid':
            pdf = render_subscription_invoice(invoice)
        else:
            raise NotFound('Invoice download is not available.')
        log_tenant_action(
            organization=request.organization, actor_user=request.user,
            action='Downloaded invoice', action_category='billing',
            target_entity_type='invoice', target_entity_id=invoice.invoice_id,
            target_display=invoice.number, request=request,
        )
        response = HttpResponse(pdf, content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="invoice-{invoice.invoice_id}.pdf"'
        return response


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
