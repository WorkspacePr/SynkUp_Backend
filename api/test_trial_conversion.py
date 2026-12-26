"""Trial boundary, recovery, authority and quota regression tests."""
from datetime import timedelta
from unittest.mock import patch
from types import SimpleNamespace

from django.db import transaction, close_old_connections
from django.test import TransactionTestCase, skipUnlessDBFeature, override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from api import test_subscription_billing as fixtures
from api import test_member_api as mobile_fixtures
from api.test_paystack import CONFIG
from api.models import (OrganizationSubscription, OrganizationUsers, OrganizationRole,
                        OrganizationUserRole, PaystackCheckout, Unit, Modules, Organizations)
from api.services.plan_enforcement_service import (
    _effective_subscription_status, check_subscription_can_write, get_plan_limits,
    enforce_plan_limit_or_raise, PlanEnforcementError,
)
from api.services.subscription_billing_service import get_subscription_overview


@override_settings(**CONFIG)
class TrialConversionTests(APITestCase):
    setUp = fixtures.SubscriptionBillingAPITests.setUp
    authenticate = fixtures.SubscriptionBillingAPITests.authenticate

    def trial(self, end=None):
        self.subscription.status = 'trial'
        self.subscription.trial_started_at = timezone.now() - timedelta(days=14)
        self.subscription.trial_ends_at = end or timezone.now() - timedelta(seconds=1)
        self.subscription.save()

    def test_exact_boundary_and_missing_job(self):
        end = timezone.now()
        self.trial(end)
        with patch('api.services.plan_enforcement_service.timezone.now', return_value=end - timedelta(microseconds=1)):
            self.assertTrue(check_subscription_can_write(self.org)[0])
        with patch('api.services.plan_enforcement_service.timezone.now', return_value=end):
            self.assertEqual(_effective_subscription_status(self.subscription), 'trial_expired')
            overview = get_subscription_overview(self.org)
            self.assertTrue(overview['read_only'])
            self.assertEqual(overview['usage']['users']['limit'], 25)
            self.assertEqual(overview['usage']['units']['limit'], 3)
            self.assertEqual(overview['feature_tier'], 'trial')
            self.assertFalse(overview['entitlements']['priority_support'])
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.status, 'trial')

    def test_expired_reads_recovery_and_alternate_write_routes(self):
        self.trial()
        for path in ['/api/subscription/', '/api/subscription/plans/', '/api/units/']:
            self.assertEqual(self.client.get(path).status_code, 200, path)
        for method, path in [('post', '/api/units/'), ('patch', '/api/users/123/'),
                             ('delete', '/api/audiences/123/'), ('post', '/api/v1/audiences/'),
                             ('post', '/api/v1/sessions/'), ('post', '/api/v1/attendance/check-in/'),
                             ('post', '/api/reports/')]:
            response = getattr(self.client, method)(path, {}, format='json')
            self.assertEqual(response.status_code, 403, path)
            self.assertEqual(response.json()['code'], 'trial_expired', path)
            self.assertEqual(response.json()['subscription_url'], '/dashboard/subscription')
        # Validation of account fields remains available after expiry.
        response = self.client.patch('/api/settings/account/profile/', {'first_name': 'Updated'}, format='json')
        self.assertEqual(response.status_code, 200, response.data)

    def test_billing_authority_is_independent_of_expiry(self):
        self.trial()
        for role in ['Super Admin', 'Unit Admin', 'Audience Admin']:
            OrganizationUserRole.objects.filter(user=self.admin, organization=self.org).delete()
            obj, _ = OrganizationRole.objects.get_or_create(organization=self.org, name=role)
            OrganizationUserRole.objects.create(user=self.admin, organization=self.org, role=obj)
            OrganizationUsers.objects.filter(user=self.admin).update(is_primary_admin=False)
            for path, body in [('/api/subscription/checkout/', {'plan_id': 'basic', 'billing_cycle': 'monthly'}),
                               ('/api/subscription/plan-change/', {'plan': 'pro'}),
                               ('/api/subscription/billing-cycle/', {'billing_cycle': 'annual'}),
                               ('/api/subscription/payment-method/setup/', {})]:
                response = self.client.post(path, body, format='json')
                self.assertEqual(response.status_code, 403, (role, path))

    def test_suspended_and_foreign_context_cannot_checkout(self):
        OrganizationUsers.objects.filter(user=self.admin).update(access_status='suspended')
        self.assertEqual(self.client.post('/api/subscription/checkout/', {}).status_code, 403)
        OrganizationUsers.objects.filter(user=self.admin).update(access_status='active')
        self.authenticate(self.admin, self.other_org)
        self.assertEqual(self.client.post('/api/subscription/checkout/', {}).status_code, 403)

    def test_catalog_matrix_pending_failed_success_and_restoration(self):
        self.plan.max_users_allowed = 25
        self.plan.save()
        for plan in [self.plan, self.other_plan]:
            for cycle in ['monthly', 'annual']:
                with self.subTest(plan=plan.pk, cycle=cycle):
                    PaystackCheckout.objects.all().delete()
                    self.trial()
                    def initialize(method, path, payload):
                        return {'reference': payload['reference'], 'authorization_url': 'https://checkout.paystack.com/example'}
                    with patch('api.services.paystack_service._call', side_effect=initialize):
                        response = self.client.post('/api/subscription/checkout/', {'plan_id': plan.pk, 'billing_cycle': cycle}, format='json')
                    self.assertEqual(response.status_code, 200, response.data)
                    checkout = PaystackCheckout.objects.get(pk=response.data['reference'])
                    self.assertTrue(get_subscription_overview(self.org)['read_only'])
                    for state in ['pending', 'failed']:
                        with patch('api.services.paystack_service._call', return_value={'status': state}):
                            result = self.client.post('/api/subscription/verify/', {'reference': checkout.pk})
                        self.assertEqual(result.data['status'], state)
                        self.assertTrue(get_subscription_overview(self.org)['read_only'])
                    # A definitively failed checkout must be replaced, not activated.
                    PaystackCheckout.objects.filter(pk=checkout.pk).update(status='pending')
                    paid_at = timezone.now()
                    verified = {'status': 'success', 'reference': checkout.pk, 'amount': checkout.amount_kobo,
                                'currency': 'NGN', 'plan': {'plan_code': checkout.provider_plan_code},
                                'customer': {'email': self.admin.email, 'customer_code': 'CUS_example'},
                                'paid_at': paid_at.isoformat()}
                    with patch('api.services.paystack_service._call', return_value=verified):
                        for _ in range(2):
                            result = self.client.post('/api/subscription/verify/', {'reference': checkout.pk})
                            self.assertEqual(result.data['status'], 'success', result.data)
                    self.assertFalse(result.data['subscription']['read_only'])
                    self.assertEqual(result.data['subscription']['plan'], plan.pk)
                    self.assertGreater(result.data['subscription']['renewal_or_expiry_date'], paid_at)

    def test_over_capacity_prevents_charge_and_enterprise_is_contact_only(self):
        self.trial(timezone.now() + timedelta(days=7))
        with patch('api.services.paystack_service._call') as provider:
            response = self.client.post('/api/subscription/checkout/', {'plan_id': 'basic', 'billing_cycle': 'monthly'})
            self.assertEqual(response.status_code, 403, response.data)
            self.assertEqual(response.data['code'], 'plan_limit_reached')
            provider.assert_not_called()
            response = self.client.post('/api/subscription/checkout/', {'plan_id': 'enterprise', 'billing_cycle': 'monthly'})
            self.assertEqual(response.status_code, 400)

    def test_legacy_subscription_cannot_grant_access(self):
        self.trial()
        response = self.client.post('/api/organization-subscriptions/', {'organization_id': self.org.pk, 'plan_id': 'pro'}, format='json')
        self.assertEqual(response.status_code, 400, response.data)
        response = self.client.patch(f'/api/organization-subscriptions/{self.subscription.pk}/', {'status': 'active'}, format='json')
        self.assertEqual(response.status_code, 405)
        self.assertTrue(get_subscription_overview(self.org)['read_only'])

    def test_paid_boundary_and_grace(self):
        end = timezone.now()
        self.subscription.current_period_ends_at = end
        self.subscription.expires_at = None
        self.assertEqual(_effective_subscription_status(self.subscription), 'subscription_expired')
        self.subscription.grace_ends_at = end + timedelta(days=3)
        self.assertEqual(_effective_subscription_status(self.subscription), 'grace')
        self.subscription.cancel_at_period_end = True
        self.assertEqual(_effective_subscription_status(self.subscription), 'subscription_expired')

    def test_profile_and_onboarding_retries_do_not_restart_trial(self):
        from api.services.onboarding_service import initialize_onboarding_for_organization
        from api.services.organization_service import update_organization
        self.trial()
        dates = (self.subscription.trial_started_at, self.subscription.trial_ends_at)
        initialize_onboarding_for_organization(self.org, self.admin)
        initialize_onboarding_for_organization(self.org, self.admin)
        update_organization(SimpleNamespace(validated_data={'name': 'Updated', 'plan_obj': self.other_plan}), self.org, self.admin)
        self.subscription.refresh_from_db()
        self.assertEqual((self.subscription.trial_started_at, self.subscription.trial_ends_at), dates)
        self.assertEqual(self.subscription.plan_id, self.plan.pk)

    def test_false_entitlement_blocks_report_writes(self):
        response = self.client.post('/api/reports/', {}, format='json')
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()['code'], 'feature_not_in_plan')

    def test_reactivation_cannot_bypass_user_limit_and_is_rolled_back(self):
        OrganizationUsers.objects.filter(user=self.member, organization=self.org).update(is_active=False, membership_status='suspended')
        response = self.client.post(f'/api/users/{self.member.pk}/activate/', {'reason': 'Restore access'}, format='json')
        self.assertEqual(response.status_code, 403, getattr(response, 'data', response.content))
        self.assertEqual(response.json()['code'], 'plan_limit_reached')
        membership = OrganizationUsers.objects.get(user=self.member, organization=self.org)
        self.assertFalse(membership.is_active)


@override_settings(QR_SIGNING_KEY='member-tests-signing-key-with-at-least-32-bytes')
class MobileTrialExpiryTests(APITestCase):
    setUp = mobile_fixtures.MemberAPITests.setUp
    scan = mobile_fixtures.MemberAPITests.scan

    def test_expired_mobile_checkin_blocked_but_reads_survive(self):
        OrganizationSubscription.objects.filter(organization=self.org).update(
            status='trial', trial_ends_at=timezone.now() - timedelta(seconds=1))
        response = self.scan()
        self.assertEqual(response.status_code, 403, response.data)
        self.assertEqual(response.data['code'], 'trial_expired')
        self.assertEqual(response.data['subscription_url'], '/dashboard/subscription')
        self.assertEqual(self.client.get('/api/member/attendance/').status_code, 200)


class ConcurrentQuotaTests(TransactionTestCase):
    @skipUnlessDBFeature('has_select_for_update')
    def test_only_one_concurrent_unit_creation_fits(self):
        self.run_quota_race('unit')

    @skipUnlessDBFeature('has_select_for_update')
    def test_only_one_concurrent_member_creation_fits(self):
        self.run_quota_race('member')

    def run_quota_race(self, resource):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from api.models import Plan, PlanModule, OrganizationModules, Users
        plan = Plan.objects.create(plan='quota-test', amount_monthly=1, amount_yearly=10, max_units_allowed=1, max_users_allowed=1)
        module = Modules.objects.create(module_id=9876, module_name='User Management', is_active=True)
        PlanModule.objects.create(plan=plan, module=module)
        org = Organizations.objects.create(name='Quota', slug='quota', subdomain='quota')
        OrganizationSubscription.objects.create(organization=org, plan=plan, status='active')
        OrganizationModules.objects.create(organization=org, module=module)
        users = [Users.objects.create(email=f'quota{index}@example.test', username=f'quota{index}') for index in range(2)]
        barrier = Barrier(2)
        def create(index):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                with transaction.atomic():
                    enforce_plan_limit_or_raise(org, f'create_{resource}')
                    if resource == 'unit':
                        Unit.objects.create(organization=org, name=f'Unit {index}')
                    else:
                        OrganizationUsers.objects.create(organization=org, user=users[index], is_active=True, membership_status='active')
                return 'created'
            except PlanEnforcementError:
                return 'blocked'
            finally:
                close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(create, [0, 1]))
        self.assertCountEqual(results, ['created', 'blocked'])
        model = Unit if resource == 'unit' else OrganizationUsers
        self.assertEqual(model.objects.filter(organization=org).count(), 1)
