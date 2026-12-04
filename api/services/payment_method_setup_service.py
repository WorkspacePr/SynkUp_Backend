"""Paystack-managed replacement authorization for an existing subscription."""
from datetime import timedelta
from urllib.parse import quote, urlsplit, urlunsplit

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from api.models import OrganizationPaymentMethod, OrganizationSubscription, PaymentMethodSetupAttempt
from api.services.paystack_service import _call, _codes


def _return_url(value):
    origin = urlsplit(settings.PAYSTACK_FRONTEND_ORIGIN.rstrip('/'))
    provided = urlsplit(value or '')
    if (provided.scheme, provided.netloc, provided.path) != (origin.scheme, origin.netloc, '/dashboard/subscription') or provided.username or provided.password or provided.fragment:
        raise ValidationError({'return_url': 'Use the configured subscription page origin and path.'})
    # The caller cannot choose where setup_id appears or supply misleading state.
    return urlunsplit((origin.scheme, origin.netloc, provided.path, '', ''))


def _provider_subscription(code):
    data = _call('GET', '/subscription/' + quote(code, safe=''))
    if data.get('subscription_code') != code:
        raise ValidationError({'detail': 'Paystack subscription identity mismatch.'})
    return data


def _resolve_missing_subscription_code(sub, method):
    """Recover a webhook-missing code only when Paystack has one exact match."""
    if sub.provider_subscription_code:
        return sub.provider_subscription_code
    customer = _call('GET', '/customer/' + quote(sub.provider_customer_code, safe=''))
    if customer.get('customer_code') != sub.provider_customer_code or not customer.get('id'):
        raise ValidationError({'detail': 'Cannot identify the Paystack customer.'})
    rows = _call('GET', f"/subscription?customer={customer['id']}&perPage=100")
    if not isinstance(rows, list):
        raise ValidationError({'detail': 'Cannot inspect Paystack subscriptions.'})
    matches = [row for row in rows if isinstance(row, dict)
        and (row.get('customer') or {}).get('customer_code') == sub.provider_customer_code
        and (row.get('plan') or {}).get('plan_code') == _codes(sub.plan, sub.billing_cycle)
        and (row.get('authorization') or {}).get('authorization_code') == method.provider_payment_method_ref
        and row.get('status') == 'active' and row.get('subscription_code')]
    if len(matches) != 1:
        raise ValidationError({'detail': 'Cannot uniquely identify the active Paystack subscription; reconcile its webhook first.'})
    code = matches[0]['subscription_code']
    with transaction.atomic():
        locked = OrganizationSubscription.objects.select_for_update().get(pk=sub.pk)
        if locked.provider_subscription_code and locked.provider_subscription_code != code:
            raise ValidationError({'detail': 'Paystack subscription changed during reconciliation.'})
        locked.provider_subscription_code = code
        locked.save(update_fields=['provider_subscription_code', 'updated_at'])
    return code


def _authorization(data, attempt):
    customer = data.get('customer') or {}
    plan = data.get('plan') or {}
    authorization = data.get('authorization') or {}
    if (data.get('status') not in ('active', 'attention')
            or not isinstance(customer, dict) or customer.get('customer_code') != attempt.provider_customer_code
            or not isinstance(plan, dict) or plan.get('plan_code') != _codes(attempt.subscription.plan, attempt.subscription.billing_cycle)
            or not isinstance(authorization, dict) or not authorization.get('reusable')
            or not authorization.get('authorization_code')):
        raise ValidationError({'detail': 'Paystack subscription customer, plan or authorization mismatch.'})
    return authorization


def start_payment_method_setup(organization, actor, return_url):
    safe_return = _return_url(return_url)
    sub = OrganizationSubscription.objects.select_related('plan').filter(organization=organization, status='active').first()
    method = OrganizationPaymentMethod.objects.filter(organization=organization, provider='paystack').first()
    if not sub or not sub.provider_customer_code or not method:
        raise ValidationError({'detail': 'A confirmed Paystack subscription and payment method are required.'})
    code = _resolve_missing_subscription_code(sub, method)
    sub.provider_subscription_code = code
    provider = _provider_subscription(code)
    snapshot = PaymentMethodSetupAttempt(
        organization=organization, subscription=sub, actor=actor,
        provider_subscription_code=sub.provider_subscription_code,
        provider_customer_code=sub.provider_customer_code,
        previous_authorization_ref=method.provider_payment_method_ref,
        return_url=safe_return, expires_at=timezone.now() + timedelta(hours=24),
    )
    _authorization(provider, snapshot)
    if (provider.get('authorization') or {}).get('authorization_code') != method.provider_payment_method_ref:
        raise ValidationError({'detail': 'The saved card differs from Paystack. Reconcile before starting a replacement.'})
    link = _call('GET', '/subscription/' + quote(sub.provider_subscription_code, safe='') + '/manage/link').get('link', '')
    parsed = urlsplit(link)
    if parsed.scheme != 'https' or parsed.hostname not in {'paystack.com', 'www.paystack.com'}:
        raise ValidationError({'detail': 'Paystack did not return a valid management link.'})
    with transaction.atomic():
        subscription = OrganizationSubscription.objects.select_for_update().get(pk=sub.pk)
        if subscription.provider_subscription_code != snapshot.provider_subscription_code or subscription.status != 'active':
            raise ValidationError({'detail': 'Subscription changed while setup was starting.'})
        if PaymentMethodSetupAttempt.objects.filter(organization=organization, status='pending', expires_at__gt=timezone.now()).exists():
            raise ValidationError({'detail': 'A payment-method update is already pending.'})
        snapshot.save()
    return {'provider': 'paystack', 'setup_id': str(snapshot.setup_id), 'setup_url': link,
            'return_url': safe_return + '?payment_method_setup_id=' + str(snapshot.setup_id)}


def get_setup_status(attempt):
    if attempt.status == 'success':
        return {'status': 'success', 'payment_method': _display(attempt.organization)}
    if attempt.status == 'failed':
        return {'status': 'failed', 'payment_method': _display(attempt.organization)}
    if attempt.expires_at <= timezone.now():
        PaymentMethodSetupAttempt.objects.filter(pk=attempt.pk, status='pending').update(status='expired')
        return {'status': 'failed', 'payment_method': _display(attempt.organization)}
    try:
        provider = _provider_subscription(attempt.provider_subscription_code)
        auth = _authorization(provider, attempt)
    except ValidationError:
        # A provider outage or unsettled update must not replace the old card.
        return {'status': 'pending', 'payment_method': _display(attempt.organization)}
    if auth['authorization_code'] == attempt.previous_authorization_ref:
        return {'status': 'pending', 'payment_method': _display(attempt.organization)}
    with transaction.atomic():
        # Lock only this row: joining the nullable plan produces a PostgreSQL
        # outer join that cannot be used with FOR UPDATE.
        locked = PaymentMethodSetupAttempt.objects.select_for_update().get(pk=attempt.pk)
        if locked.status == 'success':
            return {'status': 'success', 'payment_method': _display(locked.organization)}
        if locked.status != 'pending' or locked.expires_at <= timezone.now():
            return {'status': 'failed', 'payment_method': _display(locked.organization)}
        sub = OrganizationSubscription.objects.select_for_update().get(pk=locked.subscription_id)
        if sub.provider_subscription_code != locked.provider_subscription_code or sub.provider_customer_code != locked.provider_customer_code:
            raise ValidationError({'detail': 'Subscription identity changed.'})
        method = OrganizationPaymentMethod.objects.select_for_update().get(organization=locked.organization)
        if method.provider_payment_method_ref != locked.previous_authorization_ref:
            raise ValidationError({'detail': 'Payment method changed during setup.'})
        # Paystack's own subscription now points at the replacement; no local-only
        # authorization switch is performed.
        method.provider_payment_method_ref = auth['authorization_code']
        method.brand = str(auth.get('brand') or '')[:50]
        method.last4 = str(auth.get('last4') or '')[-4:]
        method.expiry_month = auth.get('exp_month') or None
        method.expiry_year = auth.get('exp_year') or None
        method.save(update_fields=['provider_payment_method_ref', 'brand', 'last4', 'expiry_month', 'expiry_year', 'updated_at'])
        locked.status, locked.completed_at = 'success', timezone.now()
        locked.save(update_fields=['status', 'completed_at'])
    return {'status': 'success', 'payment_method': _display(attempt.organization)}


def _display(organization):
    method = OrganizationPaymentMethod.objects.filter(organization=organization).first()
    if not method:
        return None
    return {key: getattr(method, key) for key in ('provider', 'brand', 'last4', 'expiry_month', 'expiry_year', 'is_default', 'updated_at')}
