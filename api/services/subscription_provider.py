import hashlib
import hmac
import json
import uuid
from abc import ABC, abstractmethod

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


class BillingProviderError(Exception):
    pass


class BillingProvider(ABC):
    name = None

    @abstractmethod
    def create_payment_method_setup(self, organization, return_url=None):
        raise NotImplementedError

    @abstractmethod
    def verify_webhook(self, raw_body, signature):
        raise NotImplementedError

    @abstractmethod
    def invoice_download_url(self, invoice):
        raise NotImplementedError


class MockBillingProvider(BillingProvider):
    """Local MVP provider. It stores opaque references only and never card data."""

    name = 'mock'

    def create_payment_method_setup(self, organization, return_url=None):
        setup_id = f"mock_setup_{uuid.uuid4().hex}"
        return {
            'provider': self.name,
            'setup_id': setup_id,
            'setup_url': return_url or f"https://billing.mock.invalid/setup/{setup_id}",
        }

    def verify_webhook(self, raw_body, signature):
        secret = settings.BILLING_WEBHOOK_SECRET
        if not secret or (not settings.DEBUG and secret == 'local-mock-webhook-secret'):
            raise ImproperlyConfigured('A private BILLING_WEBHOOK_SECRET must be configured outside development.')
        expected = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
        if not signature or not hmac.compare_digest(signature, expected):
            raise BillingProviderError('Invalid webhook signature.')
        try:
            return json.loads(raw_body.decode('utf-8'))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise BillingProviderError('Invalid webhook payload.') from exc

    def invoice_download_url(self, invoice):
        return invoice.provider_download_url or invoice.provider_receipt_url or None


def get_billing_provider():
    provider_name = getattr(settings, 'BILLING_PROVIDER', 'mock').lower()
    if provider_name == 'mock':
        return MockBillingProvider()
    raise ImproperlyConfigured(
        f"Billing provider '{provider_name}' is not implemented. Configure the production adapter first."
    )
