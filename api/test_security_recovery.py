import hashlib
import hmac

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, override_settings
from rest_framework.test import APITestCase
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from api.models import Users
from api.services.subscription_provider import MockBillingProvider


class RefreshRotationSecurityTests(APITestCase):
    def test_refresh_rotation_rejects_the_previous_token(self):
        user = Users.objects.create(
            email='rotation-fixture@example.test', username='rotation-fixture', password='!'
        )
        original = str(RefreshToken.for_user(user))
        response = self.client.post('/api/auth/token/refresh/', {'refresh': original}, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertNotEqual(response.data['refresh'], original)
        with self.assertRaises(TokenError):
            RefreshToken(original)
        replay = self.client.post('/api/auth/token/refresh/', {'refresh': original}, format='json')
        self.assertEqual(replay.status_code, 401)


class BillingWebhookSecurityTests(SimpleTestCase):
    @override_settings(DEBUG=False, BILLING_WEBHOOK_SECRET='local-mock-webhook-secret')
    def test_production_rejects_the_public_development_secret(self):
        payload = b'{"fixture":true}'
        signature = hmac.new(b'local-mock-webhook-secret', payload, hashlib.sha256).hexdigest()
        with self.assertRaises(ImproperlyConfigured):
            MockBillingProvider().verify_webhook(payload, signature)

    @override_settings(DEBUG=False, BILLING_WEBHOOK_SECRET='configured-test-secret')
    def test_configured_webhook_secret_still_verifies(self):
        payload = b'{"fixture":true}'
        signature = hmac.new(b'configured-test-secret', payload, hashlib.sha256).hexdigest()
        self.assertEqual(MockBillingProvider().verify_webhook(payload, signature), {'fixture': True})

    @override_settings(DEBUG=False, BILLING_WEBHOOK_SECRET='')
    def test_unconfigured_production_webhook_fails_closed(self):
        with self.assertRaises(ImproperlyConfigured):
            MockBillingProvider().verify_webhook(b'{}', 'untrusted-signature')
