import hashlib
import hmac
import json
from datetime import timedelta
from unittest.mock import patch

from django.test import override_settings
from django.utils import timezone

from api.models import BillingWebhookEvent, Invoice, OrganizationUsers, PaystackCheckout
from api.models import OrganizationPaymentMethod, PaymentMethodSetupAttempt
from api.services.paystack_service import receive_webhook
from api.services.subscription_service import cancel_subscription
from api.services.plan_enforcement_service import check_subscription_can_write
from api.test_subscription_billing import SubscriptionBillingAPITests


CONFIG = {
    'PAYSTACK_SECRET_KEY': 'sk_test_placeholder',
    'PAYSTACK_WEBHOOK_SECRET': 'whsec_placeholder',
    'PAYSTACK_FRONTEND_ORIGIN': 'https://app.example.test',
    'PAYSTACK_PLAN_CODES': {'basic': {'monthly': 'PLN_basic', 'annual': 'PLN_basic_year'},
                            'pro': {'monthly': 'PLN_pro', 'annual': 'PLN_pro_year'}},
    'SUBSCRIPTION_GRACE_DAYS': 3,
}


@override_settings(**CONFIG)
class PaystackTests(SubscriptionBillingAPITests):
    @override_settings(PAYSTACK_SECRET_KEY='')
    def test_plan_cycle_and_payment_setup_actions_are_scheduled_and_audited(self):
        super().test_plan_cycle_and_payment_setup_actions_are_scheduled_and_audited()

    def setUp(self):
        super().setUp()
        self.plan.max_users_allowed = 2
        self.plan.save(update_fields=['max_users_allowed'])
        OrganizationUsers.objects.filter(user=self.admin, organization=self.org).update(is_primary_admin=True)
        self.subscription.status = 'trial'
        self.subscription.current_period_ends_at = None
        self.subscription.trial_ends_at = timezone.now() + timedelta(days=7)
        self.subscription.save()

    def test_existing_user_and_unit_plan_limits(self):
        self.subscription.status = 'active'
        self.subscription.save(update_fields=['status'])
        self.plan.max_users_allowed = 1
        self.plan.save(update_fields=['max_users_allowed'])
        super().test_existing_user_and_unit_plan_limits()

    def checkout(self):
        with patch('api.services.paystack_service._call', return_value={
                'reference': 'ignored', 'authorization_url': 'https://checkout.paystack.com/abc'}) as provider:
            def initialize(method, path, body):
                return {'reference': body['reference'], 'authorization_url': 'https://checkout.paystack.com/abc'}
            provider.side_effect = initialize
            response = self.client.post('/api/subscription/checkout/',
                {'plan_id': 'basic', 'billing_cycle': 'monthly'}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        return PaystackCheckout.objects.get(pk=response.data['reference'])

    def verified(self, checkout, **changes):
        data = {'status': 'success', 'reference': checkout.reference, 'amount': 10000,
                'currency': 'NGN', 'customer': {'email': self.admin.email, 'customer_code': 'CUS_one'},
                'plan': {'plan_code': 'PLN_basic'}, 'paid_at': timezone.now().isoformat()}
        data.update(changes)
        return data

    def webhook(self, kind, data, signature=True):
        raw = json.dumps({'event': kind, 'data': data}).encode()
        mac = hmac.new(CONFIG['PAYSTACK_SECRET_KEY'].encode(), raw, hashlib.sha512).hexdigest()
        return self.client.post('/api/subscription/webhooks/paystack/', raw, content_type='application/json',
                                HTTP_X_PAYSTACK_SIGNATURE=mac if signature else 'forged')

    def test_checkout_scope_and_abandoned_reference(self):
        checkout = self.checkout()
        self.authenticate(self.member, self.org)
        self.assertEqual(self.client.post('/api/subscription/verify/', {'reference': checkout.pk}).status_code, 403)
        self.authenticate(self.admin, self.other_org)
        self.assertIn(self.client.post('/api/subscription/verify/', {'reference': checkout.pk}).status_code, (403, 404))
        self.authenticate(self.admin, self.org)
        with patch('api.services.paystack_service._call', return_value={'status': 'abandoned'}):
            self.assertEqual(self.client.post('/api/subscription/verify/', {'reference': checkout.pk}).data['status'], 'failed')
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.status, 'trial')

    def test_verify_idempotence_and_amount_mismatch(self):
        checkout = self.checkout()
        with patch('api.services.paystack_service._call', return_value=self.verified(checkout, amount=9999)):
            self.assertEqual(self.client.post('/api/subscription/verify/', {'reference': checkout.pk}).status_code, 400)
        with patch('api.services.paystack_service._call', return_value=self.verified(checkout)):
            for _ in range(2):
                response = self.client.post('/api/subscription/verify/', {'reference': checkout.pk})
                self.assertEqual(response.data['status'], 'success')
        self.assertEqual(Invoice.objects.filter(provider_invoice_ref=checkout.pk).count(), 1)

    def test_early_conversion_starts_at_confirmed_payment_and_callback_does_not_activate(self):
        from dateutil.relativedelta import relativedelta
        checkout = self.checkout()
        self.assertEqual(self.client.get('/api/subscription/', {'reference': checkout.pk}).data['status'], 'trial')
        self.subscription.refresh_from_db()
        self.assertTrue(check_subscription_can_write(self.org)[0])
        paid_at = timezone.now()
        with patch('api.services.paystack_service._call', return_value=self.verified(checkout, paid_at=paid_at.isoformat())):
            result = self.client.post('/api/subscription/verify/', {'reference': checkout.pk})
        self.assertEqual(result.data['subscription']['renewal_or_expiry_date'], paid_at + relativedelta(months=1))

    def test_pending_checkout_is_not_replaced_and_trial_dates_are_preserved(self):
        checkout = self.checkout()
        self.subscription.refresh_from_db()
        end = self.subscription.trial_ends_at
        with patch('api.services.paystack_service._call') as provider:
            response = self.client.post('/api/subscription/checkout/', {'plan_id': 'pro', 'billing_cycle': 'annual'})
            self.assertEqual(response.status_code, 400)
            provider.assert_not_called()
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.trial_ends_at, end)
        self.assertEqual(self.subscription.status, 'trial')
        self.assertEqual(PaystackCheckout.objects.filter(organization=self.org).count(), 1)

    def test_reconciliation_does_not_release_an_unresolved_hosted_charge(self):
        from django.core.management import call_command
        from io import StringIO
        checkout = self.checkout()
        PaystackCheckout.objects.filter(pk=checkout.pk).update(expires_at=timezone.now() - timedelta(hours=1))
        with patch('api.services.paystack_service._call', return_value={'status': 'pending'}):
            call_command('reconcile_paystack', stdout=StringIO(), stderr=StringIO())
        checkout.refresh_from_db()
        self.assertEqual(checkout.status, 'pending')
        with patch('api.services.paystack_service._call') as provider:
            response = self.client.post('/api/subscription/checkout/', {'plan_id': 'basic', 'billing_cycle': 'monthly'})
            self.assertEqual(response.status_code, 400)
            provider.assert_not_called()

    def test_initialization_timeout_keeps_reference_reserved(self):
        from rest_framework.exceptions import ValidationError
        with patch('api.services.paystack_service._call', side_effect=ValidationError('Provider unavailable')):
            response = self.client.post('/api/subscription/checkout/', {'plan_id': 'basic', 'billing_cycle': 'monthly'})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(PaystackCheckout.objects.filter(organization=self.org, status='pending').count(), 1)
        self.assertTrue(check_subscription_can_write(self.org)[0])
        with patch('api.services.paystack_service._call') as provider:
            response = self.client.post('/api/subscription/checkout/', {'plan_id': 'basic', 'billing_cycle': 'monthly'})
            self.assertEqual(response.status_code, 400)
            provider.assert_not_called()

    def test_verified_identity_fields_cannot_be_substituted(self):
        checkout = self.checkout()
        for changes in [{'reference': 'foreign'}, {'plan': {'plan_code': 'PLN_foreign'}},
                        {'customer': {'email': 'foreign@example.test'}}]:
            with patch('api.services.paystack_service._call', return_value=self.verified(checkout, **changes)):
                response = self.client.post('/api/subscription/verify/', {'reference': checkout.pk})
            self.assertEqual(response.status_code, 400, changes)
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.status, 'trial')

    def test_schedule_event_does_not_extend_access_and_stale_subscription_is_rejected(self):
        checkout = self.checkout()
        with patch('api.services.paystack_service._call', return_value=self.verified(checkout)):
            self.client.post('/api/subscription/verify/', {'reference': checkout.pk})
        self.subscription.refresh_from_db()
        end = self.subscription.current_period_ends_at
        payload = {'subscription_code': 'SUB_new', 'customer': {'customer_code': 'CUS_one'},
                   'plan': {'plan_code': 'PLN_basic'}, 'next_payment_date': (end + timedelta(days=90)).isoformat()}
        self.assertEqual(self.webhook('subscription.create', payload).status_code, 200)
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.current_period_ends_at, end)
        self.subscription.retired_provider_subscription_codes = ['SUB_old']
        self.subscription.save()
        self.assertEqual(self.webhook('subscription.disable', {'subscription_code': 'SUB_old', 'customer': {'customer_code': 'CUS_one'}}).status_code, 400)
        self.subscription.refresh_from_db()
        self.assertFalse(self.subscription.cancel_at_period_end)

    def test_provider_cancellation_is_confirmed_and_preserves_paid_period(self):
        self.subscription.status = 'active'
        self.subscription.current_period_ends_at = timezone.now() + timedelta(days=20)
        self.subscription.provider_subscription_code = 'SUB_one'
        self.subscription.save()
        with patch('api.services.paystack_service._call', side_effect=[{'subscription_code': 'SUB_one', 'email_token': 'opaque-test-token'}, {}]) as provider:
            cancel_subscription(self.subscription)
        self.assertEqual(provider.call_args.args[1], '/subscription/disable')
        self.assertTrue(check_subscription_can_write(self.org)[0])

    def test_expired_cancelled_provider_must_be_inactive_before_replacement(self):
        self.subscription.status = 'cancelled'
        self.subscription.current_period_ends_at = timezone.now() - timedelta(days=1)
        self.subscription.provider_subscription_code = 'SUB_old'
        self.subscription.save()
        with patch('api.services.paystack_service._call', return_value={'subscription_code': 'SUB_old', 'status': 'active'}):
            result = self.client.post('/api/subscription/checkout/', {'plan_id': 'basic', 'billing_cycle': 'monthly'})
        self.assertEqual(result.status_code, 400)
        def provider(method, path, body=None):
            if method == 'GET':
                return {'subscription_code': 'SUB_old', 'status': 'cancelled'}
            return {'reference': body['reference'], 'authorization_url': 'https://checkout.paystack.com/abc'}
        with patch('api.services.paystack_service._call', side_effect=provider):
            result = self.client.post('/api/subscription/checkout/', {'plan_id': 'basic', 'billing_cycle': 'monthly'})
        self.assertEqual(result.status_code, 200, result.data)

    def test_paid_invoice_failure_does_not_restore_grace(self):
        self.subscription.provider_subscription_code = 'SUB_one'
        self.subscription.status = 'active'
        self.subscription.current_period_ends_at = timezone.now() + timedelta(days=30)
        self.subscription.save()
        Invoice.objects.create(organization=self.org, subscription=self.subscription, provider_invoice_ref='INV_paid',
            amount_due=100, amount_paid=100, status='paid', issued_at=timezone.now())
        self.assertEqual(self.webhook('invoice.payment_failed', {'invoice_code': 'INV_paid', 'amount': 10000,
            'subscription': {'subscription_code': 'SUB_one'}, 'period_start': timezone.now().isoformat()}).status_code, 200)
        self.subscription.refresh_from_db()
        self.assertIsNone(self.subscription.grace_ends_at)

    def test_signed_webhook_retry_and_grace(self):
        checkout = self.checkout()
        with patch('api.services.paystack_service._call', return_value=self.verified(checkout)):
            self.assertEqual(self.webhook('charge.success', {'id': 1, 'reference': checkout.pk}).status_code, 200)
            self.assertEqual(self.webhook('charge.success', {'id': 1, 'reference': checkout.pk}).status_code, 200)
        self.assertEqual(BillingWebhookEvent.objects.filter(provider='paystack', processed_at__isnull=False).count(), 1)
        self.assertEqual(self.webhook('subscription.disable', {'subscription_code': 'SUB_one'}, False).status_code, 400)
        self.subscription.refresh_from_db()
        self.subscription.provider_subscription_code = 'SUB_one'
        self.subscription.current_period_ends_at = timezone.now() - timedelta(minutes=1)
        self.subscription.save()
        failure = {'invoice_code': 'INV_failed', 'subscription': {'subscription_code': 'SUB_one'},
                   'amount': 10000, 'period_start': timezone.now().isoformat()}
        self.assertEqual(self.webhook('invoice.payment_failed', failure).status_code, 200)
        self.assertTrue(check_subscription_can_write(self.org)[0])
        self.subscription.refresh_from_db()
        self.subscription.grace_ends_at = timezone.now() - timedelta(seconds=1)
        self.subscription.save()
        self.assertFalse(check_subscription_can_write(self.org)[0])

    def test_cancellation_preserves_paid_through_access(self):
        checkout = self.checkout()
        with patch('api.services.paystack_service._call', return_value=self.verified(checkout)):
            self.client.post('/api/subscription/verify/', {'reference': checkout.pk})
        self.subscription.refresh_from_db()
        self.subscription.provider_subscription_code = 'SUB_one'
        self.subscription.save()
        with patch('api.services.paystack_service._call', return_value={'subscription_code': 'SUB_one', 'status': 'non-renewing'}):
            self.assertEqual(self.webhook('subscription.not_renew', {'subscription_code': 'SUB_one'}).status_code, 200)
        self.assertTrue(check_subscription_can_write(self.org)[0])
        self.subscription.refresh_from_db()
        self.subscription.current_period_ends_at = timezone.now() - timedelta(seconds=1)
        self.subscription.save()
        self.assertFalse(check_subscription_can_write(self.org)[0])

    def test_renewal_verifies_charge_and_does_not_extend_twice(self):
        checkout = self.checkout()
        with patch('api.services.paystack_service._call', return_value=self.verified(checkout)):
            self.client.post('/api/subscription/verify/', {'reference': checkout.pk})
        self.subscription.refresh_from_db()
        self.subscription.provider_subscription_code = 'SUB_one'
        self.subscription.current_period_ends_at = timezone.now() - timedelta(minutes=1)
        self.subscription.save()
        renewal = self.verified(checkout, reference='renewal_1')
        with patch('api.services.paystack_service._call', return_value=renewal):
            payload = {'reference': 'renewal_1', 'subscription': {'subscription_code': 'SUB_one'}}
            self.assertEqual(self.webhook('charge.success', payload).status_code, 200)
            self.subscription.refresh_from_db()
            end = self.subscription.current_period_ends_at
            self.assertEqual(self.webhook('charge.success', payload).status_code, 200)
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.current_period_ends_at, end)
        self.assertEqual(Invoice.objects.filter(provider_invoice_ref='renewal_1').count(), 1)

    def test_currency_mismatch_and_new_signing_secret(self):
        checkout = self.checkout()
        with patch('api.services.paystack_service._call', return_value=self.verified(checkout, currency='USD')):
            self.assertEqual(self.client.post('/api/subscription/verify/', {'reference': checkout.pk}).status_code, 400)
        raw = json.dumps({'event': 'subscription.not_renew', 'data': {'subscription_code': 'SUB_one'}}).encode()
        stamp = str(int(timezone.now().timestamp()))
        mac = hmac.new(CONFIG['PAYSTACK_WEBHOOK_SECRET'].encode(), stamp.encode() + b'.' + raw, hashlib.sha512).hexdigest()
        self.subscription.provider_subscription_code = 'SUB_one'
        self.subscription.save()
        with patch('api.services.paystack_service._call', return_value={'subscription_code': 'SUB_one', 'status': 'non-renewing'}):
            response = self.client.post('/api/subscription/webhooks/paystack/', raw, content_type='application/json',
                HTTP_PAYSTACK_SIGNATURE=f't={stamp},v1=whk_test:{mac}')
        self.assertEqual(response.status_code, 200, response.data)

    def test_delayed_cancellation_cannot_undo_provider_reactivation(self):
        self.subscription.provider_subscription_code = 'SUB_one'
        self.subscription.save()
        with patch('api.services.paystack_service._call', return_value={'subscription_code': 'SUB_one', 'status': 'active'}):
            response = self.webhook('subscription.disable', {'subscription_code': 'SUB_one'})
        self.assertEqual(response.status_code, 200, response.data)
        self.subscription.refresh_from_db()
        self.assertFalse(self.subscription.cancel_at_period_end)

    def test_invoice_download_streams_authorized_pdf(self):
        invoice = Invoice.objects.create(organization=self.org, subscription=self.subscription,
            provider='paystack', provider_invoice_ref='INV_pdf', amount_due=100,
            issued_at=timezone.now(), provider_download_url='https://receipt.paystack.com/test.pdf')
        with patch('api.views.subscription_billing_view.requests.get') as get:
            get.return_value.headers = {'Content-Type': 'application/pdf'}
            get.return_value.content = b'%PDF-1.4 example'
            response = self.client.get(f'/api/subscription/invoices/{invoice.pk}/download/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b'%PDF-1.4 example')
        self.assertEqual(get.call_args.kwargs['allow_redirects'], False)

    def test_paid_paystack_invoice_without_provider_pdf_downloads_record(self):
        paid = Invoice.objects.create(organization=self.org, subscription=self.subscription,
            provider='paystack', provider_invoice_ref='synkup_verified', number='synkup_verified',
            status='paid', amount_due=100, amount_paid=100, issued_at=timezone.now(), paid_at=timezone.now())
        response = self.client.get(f'/api/subscription/invoices/{paid.pk}/download/')
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.content.startswith(b'%PDF-1.4'))
        self.assertIn(b'NGN 100.00', response.content)
        foreign = Invoice.objects.create(organization=self.other_org, subscription=self.other_subscription,
            provider='paystack', provider_invoice_ref='foreign_verified', status='paid',
            amount_due=200, amount_paid=200, issued_at=timezone.now(), paid_at=timezone.now())
        self.assertEqual(self.client.get(f'/api/subscription/invoices/{foreign.pk}/download/').status_code, 404)

    def test_card_update_is_pending_until_provider_subscription_changes(self):
        checkout = self.checkout()
        initial = self.verified(checkout, authorization={
            'reusable': True, 'authorization_code': 'AUTH_old', 'brand': 'visa',
            'last4': '4081', 'exp_month': '12', 'exp_year': '2030'})
        with patch('api.services.paystack_service._call', return_value=initial):
            self.client.post('/api/subscription/verify/', {'reference': checkout.pk})
        self.subscription.refresh_from_db()
        self.subscription.provider_subscription_code = 'SUB_one'
        self.subscription.save()
        provider = {'subscription_code': 'SUB_one', 'status': 'active', 'customer': {'customer_code': 'CUS_one'},
            'plan': {'plan_code': 'PLN_basic'}, 'authorization': initial['authorization']}
        def provider_call(method, path, *args):
            if path.endswith('/manage/link'):
                return {'link': 'https://paystack.com/manage/subscriptions/test?subscription_token=opaque'}
            return provider
        with patch('api.services.payment_method_setup_service._call', side_effect=provider_call):
            response = self.client.post('/api/subscription/payment-method/setup/',
                {'return_url': 'https://app.example.test/dashboard/subscription'}, format='json')
            self.assertEqual(response.status_code, 201, response.data)
            setup_id = response.data['setup_id']
            path = f'/api/subscription/payment-method/setup/{setup_id}/'
            self.assertEqual(self.client.get(path).data['status'], 'pending')
            self.assertEqual(OrganizationPaymentMethod.objects.get(organization=self.org).last4, '4081')
            provider['authorization'] = {'reusable': True, 'authorization_code': 'AUTH_new',
                'brand': 'mastercard', 'last4': '1234', 'exp_month': '11', 'exp_year': '2032'}
            self.assertEqual(self.client.get(path).data['status'], 'success')
            self.assertEqual(self.client.get(path).data['status'], 'success')
        self.assertEqual(OrganizationPaymentMethod.objects.get(organization=self.org).last4, '1234')
        self.subscription.refresh_from_db()
        self.subscription.current_period_ends_at = timezone.now() - timedelta(minutes=1)
        self.subscription.save(update_fields=['current_period_ends_at'])
        with patch('api.services.paystack_service._call', return_value=self.verified(checkout,
                reference='renew_after_update', authorization=initial['authorization'])):
            self.assertEqual(self.webhook('charge.success', {'reference': 'renew_after_update',
                'subscription': {'subscription_code': 'SUB_one'}}).status_code, 200)
        self.assertEqual(OrganizationPaymentMethod.objects.get(organization=self.org).last4, '1234')
        self.authenticate(self.admin, self.other_org)
        self.assertIn(self.client.get(path).status_code, (403, 404))
        self.authenticate(self.member, self.org)
        self.assertEqual(self.client.get(path).status_code, 403)

    def test_card_setup_rejects_untrusted_return_and_preserves_old_method(self):
        checkout = self.checkout()
        initial = self.verified(checkout, authorization={
            'reusable': True, 'authorization_code': 'AUTH_old', 'brand': 'visa',
            'last4': '4081', 'exp_month': '12', 'exp_year': '2030'})
        with patch('api.services.paystack_service._call', return_value=initial):
            self.client.post('/api/subscription/verify/', {'reference': checkout.pk})
        self.subscription.refresh_from_db()
        self.subscription.provider_subscription_code = 'SUB_one'
        self.subscription.save()
        self.assertEqual(self.client.post('/api/subscription/payment-method/setup/',
            {'return_url': 'https://evil.example/dashboard/subscription'}, format='json').status_code, 400)
        attempt = PaymentMethodSetupAttempt.objects.create(organization=self.org,
            subscription=self.subscription, actor=self.admin, provider_subscription_code='SUB_one',
            provider_customer_code='CUS_one', previous_authorization_ref='AUTH_old',
            return_url='https://app.example.test/dashboard/subscription', expires_at=timezone.now() - timedelta(seconds=1))
        path = f'/api/subscription/payment-method/setup/{attempt.pk}/'
        self.assertEqual(self.client.get(path).data['status'], 'failed')
        self.assertEqual(OrganizationPaymentMethod.objects.get(organization=self.org).last4, '4081')
