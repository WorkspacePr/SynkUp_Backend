import hashlib
import hmac
import json
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from api.models import (
    BillingWebhookEvent, Invoice, OrganizationPaymentMethod, OrganizationRole,
    OrganizationSubscription, OrganizationUserRole, OrganizationUsers, Organizations, Plan, TenantAuditLog, Unit, Users,
)
from api.services.plan_enforcement_service import check_unit_limit, check_user_limit


@override_settings(BILLING_PROVIDER='mock', BILLING_WEBHOOK_SECRET='test-webhook-secret')
class SubscriptionBillingAPITests(APITestCase):
    def setUp(self):
        self.plan, _ = Plan.objects.update_or_create(plan='basic', defaults={'feature_tier': 'basic', 'amount_monthly': 100, 'amount_yearly': 1000, 'max_users_allowed': 1, 'max_units_allowed': 1, 'entitlements': {'reports': False}})
        self.other_plan, _ = Plan.objects.update_or_create(plan='pro', defaults={'feature_tier': 'pro', 'amount_monthly': 200, 'amount_yearly': 2000, 'max_users_allowed': 10, 'max_units_allowed': 10, 'entitlements': {'reports': True}})
        self.org = Organizations.objects.create(name='Tenant One', slug='tenant-one', subdomain='tenant-one', organization_type='company', status='active')
        self.other_org = Organizations.objects.create(name='Tenant Two', slug='tenant-two', subdomain='tenant-two', organization_type='company', status='active')
        self.subscription = OrganizationSubscription.objects.create(organization=self.org, plan=self.plan, status='active', billing_cycle='monthly', current_period_ends_at=timezone.now() + timedelta(days=30))
        self.other_subscription = OrganizationSubscription.objects.create(organization=self.other_org, plan=self.other_plan, status='active')
        self.admin = Users.objects.create(email='admin@example.com', username='admin', password='!')
        self.member = Users.objects.create(email='member@example.com', username='member', password='!')
        for user in (self.admin, self.member):
            OrganizationUsers.objects.create(organization=self.org, user=user, membership_status='active', access_status='active', is_active=True)
        OrganizationUsers.objects.filter(organization=self.org, user=self.admin).update(is_primary_admin=True)
        role = OrganizationRole.objects.create(organization=self.org, name='Super Admin')
        OrganizationUserRole.objects.create(organization=self.org, user=self.admin, role=role)
        self.authenticate(self.admin, self.org)

    def authenticate(self, user, organization):
        token = AccessToken.for_user(user)
        token['current_organization_id'] = organization.pk
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {token}')

    def test_overview_and_catalog_are_super_admin_only(self):
        response = self.client.get('/api/subscription/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['plan'], 'basic')
        self.assertEqual(response.data['usage']['users']['used'], 2)
        self.assertFalse(response.data['read_only'])
        self.authenticate(self.member, self.org)
        self.assertEqual(self.client.get('/api/subscription/').status_code, 403)

    def test_catalog_is_public_even_with_stale_bearer_token(self):
        for authorization in ('', 'Bearer expired-or-invalid-token'):
            self.client.credentials(HTTP_AUTHORIZATION=authorization)
            response = self.client.get('/api/subscription/plans/')
            self.assertEqual(response.status_code, 200, response.data)
            self.assertIn('basic', [plan['id'] for plan in response.data['results']])
            self.assertNotIn('usage', response.data)
        self.assertEqual(self.client.get('/api/subscription/').status_code, 401)

    def test_trial_end_is_exposed_and_used_as_effective_expiry(self):
        trial_end = timezone.now() + timedelta(days=14)
        self.subscription.status = 'trial'
        self.subscription.trial_ends_at = trial_end
        self.subscription.current_period_ends_at = None
        self.subscription.next_billing_date = None
        self.subscription.expires_at = None
        self.subscription.save(update_fields=[
            'status', 'trial_ends_at', 'current_period_ends_at',
            'next_billing_date', 'expires_at',
        ])

        response = self.client.get('/api/subscription/')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['trial_ends_at'], trial_end)
        self.assertEqual(response.data['renewal_or_expiry_date'], trial_end)
        self.assertFalse(response.data['read_only'])

    def test_invoice_isolation_and_pagination(self):
        Invoice.objects.create(organization=self.org, subscription=self.subscription, provider_invoice_ref='inv_one', number='ONE', amount_due=Decimal('100'), issued_at=timezone.now(), provider_download_url='https://billing.example/one.pdf')
        foreign = Invoice.objects.create(organization=self.other_org, subscription=self.other_subscription, provider_invoice_ref='inv_two', number='TWO', amount_due=Decimal('200'), issued_at=timezone.now(), provider_download_url='https://billing.example/two.pdf')
        response = self.client.get('/api/subscription/invoices/?page=1&page_size=1')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['count'], 1)
        self.assertEqual(response.data['results'][0]['number'], 'ONE')
        self.assertEqual(self.client.get(f'/api/subscription/invoices/{foreign.invoice_id}/download/').status_code, 404)

    @override_settings(PAYSTACK_SECRET_KEY='')
    def test_plan_cycle_and_payment_setup_actions_are_scheduled_and_audited(self):
        self.assertEqual(self.client.post('/api/subscription/plan-change/', {'plan': 'pro'}, format='json').status_code, 202)
        self.assertEqual(self.client.post('/api/subscription/billing-cycle/', {'billing_cycle': 'annual'}, format='json').status_code, 202)
        setup = self.client.post('/api/subscription/payment-method/setup/', {}, format='json')
        self.assertEqual(setup.status_code, 201)
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.pending_plan_id, 'pro')
        self.assertEqual(self.subscription.pending_billing_cycle, 'annual')
        self.assertEqual(TenantAuditLog.objects.filter(organization=self.org, action_category='billing').count(), 3)

    def test_existing_user_and_unit_plan_limits(self):
        allowed, user_error = check_user_limit(self.org)
        self.assertFalse(allowed)
        self.assertEqual(user_error['code'], 'plan_limit_reached')
        Unit.objects.create(organization=self.org, name='Only Unit')
        allowed, unit_error = check_unit_limit(self.org)
        self.assertFalse(allowed)
        self.assertEqual(unit_error['code'], 'plan_limit_reached')

    def test_expired_subscription_preserves_reads_and_blocks_writes(self):
        self.subscription.status = 'expired'
        self.subscription.save(update_fields=['status'])
        overview = self.client.get('/api/subscription/')
        self.assertEqual(overview.status_code, 200)
        self.assertTrue(overview.data['read_only'])
        blocked = self.client.post('/api/units/', {'name': 'Blocked'}, format='json')
        self.assertEqual(blocked.status_code, 403)
        self.assertEqual(blocked.json()['code'], 'subscription_expired')

    def test_webhook_signature_idempotency_and_safe_payment_metadata(self):
        payload = {'id': 'evt_1', 'type': 'payment_method.updated', 'data': {'organization_id': self.org.pk, 'customer_ref': 'cus_1', 'payment_method': {'ref': 'pm_1', 'brand': 'visa', 'last4': '4242', 'expiry_month': 12, 'expiry_year': 2030, 'card_number': '4242424242424242', 'cvc': '123'}}}
        raw = json.dumps(payload, separators=(',', ':')).encode()
        signature = hmac.new(b'test-webhook-secret', raw, hashlib.sha256).hexdigest()
        first = self.client.post('/api/webhooks/billing-provider/', data=raw, content_type='application/json', HTTP_X_BILLING_SIGNATURE=signature)
        second = self.client.post('/api/webhooks/billing-provider/', data=raw, content_type='application/json', HTTP_X_BILLING_SIGNATURE=signature)
        self.assertEqual(first.status_code, 200)
        self.assertTrue(first.data['processed'])
        self.assertFalse(second.data['processed'])
        self.assertEqual(BillingWebhookEvent.objects.count(), 1)
        self.assertNotIn('card_number', BillingWebhookEvent.objects.get().payload['data']['payment_method'])
        method = OrganizationPaymentMethod.objects.get(organization=self.org)
        self.assertEqual(method.last4, '4242')
        self.assertEqual(method.provider_payment_method_ref, 'pm_1')
        self.assertEqual(self.client.get('/api/subscription/payment-method/').data['payment_method']['last4'], '4242')

    def test_invalid_webhook_signature_is_rejected(self):
        response = self.client.post('/api/webhooks/billing-provider/', data=b'{}', content_type='application/json', HTTP_X_BILLING_SIGNATURE='invalid')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(BillingWebhookEvent.objects.count(), 0)
