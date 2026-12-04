"""Paystack integration. Provider data never supplies tenant authority or catalog pricing."""
import hashlib
import hmac
import json
import uuid
from datetime import timedelta
from decimal import Decimal
from urllib.parse import quote, urlparse

import requests
from dateutil.relativedelta import relativedelta
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework.exceptions import ValidationError

from api.models import (BillingWebhookEvent, Invoice, OrganizationPaymentMethod,
                        OrganizationSubscription, PaystackCheckout, Plan)
from api.services.subscription_billing_service import get_subscription_overview


def _config():
    key = settings.PAYSTACK_SECRET_KEY
    origin = settings.PAYSTACK_FRONTEND_ORIGIN.rstrip('/')
    if not key or urlparse(origin).scheme not in ('http', 'https'):
        raise ValidationError({'detail': 'Paystack billing is not configured.'})
    if not settings.DEBUG and not origin.startswith('https://'):
        raise ValidationError({'detail': 'A secure checkout callback origin is required.'})
    return key, origin


def _call(method, path, payload=None):
    key, _ = _config()
    try:
        response = requests.request(method, 'https://api.paystack.co' + path,
                                    headers={'Authorization': 'Bearer ' + key}, json=payload, timeout=12)
        response.raise_for_status()
        body = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise ValidationError({'detail': 'Payment provider is unavailable.'}) from exc
    if body.get('status') is not True:
        raise ValidationError({'detail': 'Payment provider rejected the request.'})
    return body.get('data') or {}


def _date(value):
    if not value:
        return None
    date = parse_datetime(value) if isinstance(value, str) else value
    if date and timezone.is_naive(date):
        date = timezone.make_aware(date)
    return date


def _codes(plan, cycle):
    return settings.PAYSTACK_PLAN_CODES.get(plan.plan, {}).get(cycle)


def _amount(plan, cycle):
    return int((plan.amount_monthly if cycle == 'monthly' else plan.amount_yearly) * Decimal('100'))


def start_checkout(organization, actor, plan_id, cycle):
    if cycle not in ('monthly', 'annual'):
        raise ValidationError({'billing_cycle': 'Choose monthly or annual.'})
    plan = Plan.objects.filter(pk=plan_id, is_active=True).first()
    if not plan or plan.plan.lower() == 'enterprise':
        raise ValidationError({'plan_id': 'This plan requires contacting sales or is unavailable.'})
    code = _codes(plan, cycle)
    if not code or _amount(plan, cycle) <= 0:
        raise ValidationError({'plan_id': 'Price or Paystack plan code is not configured.'})
    _, origin = _config()
    with transaction.atomic():
        subscription = OrganizationSubscription.objects.select_for_update().get(organization=organization)
        if subscription.status in ('active', 'past_due') and subscription.current_period_ends_at and subscription.current_period_ends_at > timezone.now():
            raise ValidationError({'detail': 'A paid period is active. Changes take effect at renewal.'})
        pending = PaystackCheckout.objects.filter(organization=organization, status='pending', expires_at__gt=timezone.now()).first()
        if pending:
            raise ValidationError({'detail': 'A checkout is already pending. Complete or wait for it to expire.'})
        reference = 'synkup_' + uuid.uuid4().hex
        checkout = PaystackCheckout.objects.create(
            reference=reference, organization=organization, actor=actor, plan=plan,
            billing_cycle=cycle, payer_email=actor.email, amount_kobo=_amount(plan, cycle),
            currency='NGN', provider_plan_code=code, expires_at=timezone.now() + timedelta(hours=2),
        )
    try:
        data = _call('POST', '/transaction/initialize', {
            'email': actor.email, 'amount': checkout.amount_kobo, 'currency': 'NGN', 'plan': code,
            'reference': reference, 'callback_url': origin + '/dashboard/subscription',
        })
        url = data.get('authorization_url', '')
        if data.get('reference') != reference or urlparse(url).scheme != 'https' or urlparse(url).hostname != 'checkout.paystack.com':
            raise ValidationError({'detail': 'Invalid checkout response from payment provider.'})
    except Exception:
        PaystackCheckout.objects.filter(pk=reference, status='pending').update(status='failed')
        raise
    return {'authorization_url': url, 'reference': reference}


def _matching(data, checkout):
    customer = data.get('customer') or {}
    plan = data.get('plan') or {}
    plan_code = plan.get('plan_code') if isinstance(plan, dict) else plan
    return (data.get('reference') == checkout.reference and
            data.get('amount') == checkout.amount_kobo and
            data.get('currency') == checkout.currency and
            (customer.get('email') or '').lower() == checkout.payer_email.lower() and
            plan_code == checkout.provider_plan_code)


def _payment_method(organization, data):
    authorization = data.get('authorization') or {}
    customer = data.get('customer') or {}
    if not isinstance(authorization, dict) or not authorization.get('reusable') or not authorization.get('authorization_code'):
        return
    OrganizationPaymentMethod.objects.update_or_create(organization=organization, defaults={
        'provider': 'paystack', 'provider_customer_ref': str(customer.get('customer_code') or ''),
        'provider_payment_method_ref': authorization['authorization_code'],
        'brand': str(authorization.get('brand') or '')[:50],
        'last4': str(authorization.get('last4') or '')[-4:],
        'expiry_month': authorization.get('exp_month') or None,
        'expiry_year': authorization.get('exp_year') or None,
    })


def _record_invoice(sub, reference, amount_kobo, period_start, period_end, invoice_code=None):
    now = timezone.now()
    invoice, created = Invoice.objects.get_or_create(provider_invoice_ref=invoice_code or reference, defaults={
        'organization': sub.organization, 'subscription': sub, 'provider': 'paystack',
        'number': invoice_code or reference, 'status': 'paid', 'currency': 'NGN',
        'amount_due': Decimal(amount_kobo) / 100, 'amount_paid': Decimal(amount_kobo) / 100,
        'period_start': period_start, 'period_end': period_end, 'issued_at': now, 'paid_at': now,
    })
    if not created and invoice.organization_id != sub.organization_id:
        raise ValidationError({'detail': 'Invoice belongs to another tenant.'})
    if not created and invoice.status != 'paid':
        invoice.status, invoice.amount_paid, invoice.paid_at = 'paid', Decimal(amount_kobo) / 100, now
        invoice.save(update_fields=['status', 'amount_paid', 'paid_at'])


def verify_checkout(checkout):
    data = _call('GET', '/transaction/verify/' + quote(checkout.reference, safe=''))
    if data.get('status') != 'success':
        return {'status': 'failed' if data.get('status') in ('failed', 'abandoned') else 'pending', 'subscription': None}
    if not _matching(data, checkout):
        raise ValidationError({'detail': 'Verified transaction does not match the checkout.'})
    with transaction.atomic():
        locked = PaystackCheckout.objects.select_for_update().get(pk=checkout.pk)
        sub = OrganizationSubscription.objects.select_for_update().get(organization=locked.organization)
        if locked.status != 'paid':
            payment_time = _date(data.get('paid_at') or data.get('created_at')) or timezone.now()
            if locked.status != 'pending' or payment_time > locked.expires_at:
                raise ValidationError({'detail': 'Checkout expired or was not initialized.'})
            now = timezone.now()
            # Paystack supplies the next billing date with subscription.create; until then
            # use the paid date plus the plan interval as a conservative local deadline.
            paid_at = _date(data.get('paid_at')) or now
            period_end = paid_at + relativedelta(months=1 if locked.billing_cycle == 'monthly' else 12)
            sub.plan, sub.billing_cycle, sub.status = locked.plan, locked.billing_cycle, 'active'
            sub.current_period_ends_at = period_end
            sub.expires_at = period_end
            sub.next_billing_date = period_end
            sub.grace_ends_at = None
            sub.cancel_at_period_end = False
            customer = data.get('customer') or {}
            sub.provider_customer_code = customer.get('customer_code') or sub.provider_customer_code
            sub.save()
            _record_invoice(sub, locked.reference, locked.amount_kobo, paid_at, period_end)
            _payment_method(locked.organization, data)
            locked.status, locked.verified_at = 'paid', now
            locked.save(update_fields=['status', 'verified_at'])
    return {'status': 'success', 'subscription': get_subscription_overview(checkout.organization)}


def _verify_signature(raw, signature):
    key, _ = _config()
    if signature and signature.startswith('t='):
        secret = getattr(settings, 'PAYSTACK_WEBHOOK_SECRET', '')
        if not secret:
            raise ValidationError({'detail': 'Webhook signing secret is not configured.'})
        parts = [part.strip().split('=', 1) for part in signature.split(',') if '=' in part]
        stamps = [value for name, value in parts if name == 't']
        if len(stamps) != 1 or not stamps[0].isdigit() or abs(int(timezone.now().timestamp()) - int(stamps[0])) > 300:
            raise ValidationError({'detail': 'Invalid webhook timestamp.'})
        expected = hmac.new(secret.encode(), stamps[0].encode() + b'.' + raw, hashlib.sha512).hexdigest()
        if any(hmac.compare_digest(value.split(':', 1)[-1], expected) for name, value in parts if name == 'v1'):
            return
    else:
        expected = hmac.new(key.encode(), raw, hashlib.sha512).hexdigest()
        if signature and hmac.compare_digest(signature, expected):
            return
    raise ValidationError({'detail': 'Invalid Paystack signature.'})


def _subscription_for(data):
    nested = data.get('subscription') or {}
    code = data.get('subscription_code') or (nested.get('subscription_code') if isinstance(nested, dict) else None)
    if code:
        sub = OrganizationSubscription.objects.select_for_update().filter(provider_subscription_code=code).first()
        if sub:
            return sub
    customer = data.get('customer') or {}
    customer_code = customer.get('customer_code') if isinstance(customer, dict) else None
    if customer_code:
        matches = OrganizationSubscription.objects.select_for_update().filter(provider_customer_code=customer_code)
        if matches.count() == 1:
            return matches.first()
    # A subscription.create preceding charge.success is retried later. Email
    # alone is not a tenant identifier because one payer may own many tenants.
    return None


def _process_event(kind, data):
    if kind == 'charge.success':
        checkout = PaystackCheckout.objects.filter(reference=data.get('reference')).first()
        if checkout:
            verify_checkout(checkout)
            return
        sub = _subscription_for(data)
        if not sub:
            raise ValidationError({'detail': 'Unknown subscription charge.'})
        reference = data.get('reference')
        if not reference:
            raise ValidationError({'detail': 'Charge reference is missing.'})
        verified = _call('GET', '/transaction/verify/' + quote(reference, safe=''))
        if verified.get('status') != 'success' or verified.get('reference') != reference:
            raise ValidationError({'detail': 'Renewal charge is unverified.'})
        customer = verified.get('customer') or {}
        if (verified.get('currency') != 'NGN' or verified.get('amount') != _amount(sub.plan, sub.billing_cycle)
                or customer.get('customer_code') != sub.provider_customer_code):
            raise ValidationError({'detail': 'Renewal charge does not match the subscription.'})
        if Invoice.objects.filter(provider_invoice_ref=reference, status='paid').exists():
            return
        paid_at = _date(verified.get('paid_at')) or timezone.now()
        if sub.current_period_ends_at and paid_at < sub.current_period_ends_at - timedelta(days=2):
            raise ValidationError({'detail': 'Charge predates current paid period.'})
        period_end = paid_at + relativedelta(months=1 if sub.billing_cycle == 'monthly' else 12)
        sub.current_period_ends_at = max(sub.current_period_ends_at or period_end, period_end)
        sub.expires_at = sub.current_period_ends_at
        sub.next_billing_date = sub.current_period_ends_at
        sub.status, sub.grace_ends_at = 'active', None
        # Scheduled changes remain pending until the corresponding Paystack plan
        # switch is implemented; never grant a tier Paystack did not charge for.
        sub.save()
        _record_invoice(sub, reference, verified['amount'], paid_at, sub.current_period_ends_at)
        # Renewal receipts may arrive after a separate card update. The current
        # subscription authorization is reconciled by the setup status endpoint.
        if not OrganizationPaymentMethod.objects.filter(organization=sub.organization).exists():
            _payment_method(sub.organization, verified)
        return
    sub = _subscription_for(data)
    if not sub:
        raise ValidationError({'detail': 'Unknown Paystack subscription.'})
    if kind == 'subscription.create':
        code = data.get('subscription_code')
        customer = data.get('customer') or {}
        customer_code = customer.get('customer_code') if isinstance(customer, dict) else None
        if not code or (sub.provider_customer_code and customer_code != sub.provider_customer_code):
            raise ValidationError({'detail': 'Subscription identity mismatch.'})
        sub.provider_subscription_code = code
        sub.provider_customer_code = customer_code or sub.provider_customer_code
        next_date = _date(data.get('next_payment_date'))
        if next_date and (not sub.current_period_ends_at or next_date > sub.current_period_ends_at - timedelta(days=2)):
            sub.current_period_ends_at = next_date
            sub.expires_at = next_date
            sub.next_billing_date = next_date
        sub.save()
    elif kind in ('invoice.create', 'invoice.update', 'invoice.payment_failed'):
        code = data.get('invoice_code')
        if not code:
            raise ValidationError({'detail': 'Invoice code is missing.'})
        amount = data.get('amount')
        if amount != _amount(sub.plan, sub.billing_cycle):
            raise ValidationError({'detail': 'Invoice amount mismatch.'})
        invoice, _ = Invoice.objects.get_or_create(provider_invoice_ref=code, defaults={
            'organization': sub.organization, 'subscription': sub, 'provider': 'paystack',
            'number': code, 'status': 'open', 'currency': 'NGN', 'amount_due': Decimal(amount) / 100,
            'issued_at': timezone.now(), 'period_start': _date(data.get('period_start')),
            'period_end': _date(data.get('period_end')),
        })
        if invoice.organization_id != sub.organization_id:
            raise ValidationError({'detail': 'Invoice belongs to another tenant.'})
        if kind == 'invoice.payment_failed' or data.get('status') in ('failed', 'attention'):
            if invoice.status != 'paid':
                invoice.status = 'uncollectible'
                invoice.save(update_fields=['status'])
            failure_period = _date(data.get('period_start')) or timezone.now()
            if not sub.current_period_ends_at or failure_period >= sub.current_period_ends_at - timedelta(days=2):
                if sub.status != 'cancelled' and (not sub.current_period_ends_at or sub.current_period_ends_at <= timezone.now()):
                    sub.status = 'past_due'
                sub.grace_ends_at = (sub.current_period_ends_at or timezone.now()) + timedelta(days=settings.SUBSCRIPTION_GRACE_DAYS)
                sub.save(update_fields=['status', 'grace_ends_at', 'updated_at'])
        elif kind == 'invoice.update' and data.get('paid') is True:
            reference = (data.get('transaction') or {}).get('reference') if isinstance(data.get('transaction'), dict) else None
            if not reference:
                raise ValidationError({'detail': 'Paid invoice needs a transaction reference.'})
            _process_event('charge.success', {'reference': reference, 'subscription': {'subscription_code': sub.provider_subscription_code}})
            invoice.status, invoice.amount_paid, invoice.paid_at = 'paid', Decimal(amount) / 100, timezone.now()
            invoice.save(update_fields=['status', 'amount_paid', 'paid_at'])
    elif kind == 'subscription.not_renew':
        sub.cancel_at_period_end = True
        sub.save(update_fields=['cancel_at_period_end', 'updated_at'])
    elif kind == 'subscription.disable':
        sub.cancel_at_period_end = True
        if not sub.current_period_ends_at or sub.current_period_ends_at <= timezone.now():
            sub.status = 'cancelled'
        sub.save(update_fields=['cancel_at_period_end', 'status', 'updated_at'])


def receive_webhook(raw, signature):
    _verify_signature(raw, signature)
    try:
        payload = json.loads(raw)
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValidationError({'detail': 'Invalid webhook JSON.'}) from exc
    kind, data = payload.get('event'), payload.get('data')
    if not kind or not isinstance(data, dict):
        raise ValidationError({'detail': 'Invalid webhook event.'})
    identity = str(data.get('invoice_code') or data.get('reference') or data.get('subscription_code') or data.get('id') or '')
    if not identity:
        raise ValidationError({'detail': 'Webhook identity is missing.'})
    if kind in ('invoice.update', 'invoice.create'):
        identity += ':' + hashlib.sha256(raw).hexdigest()[:20]
    event, _ = BillingWebhookEvent.objects.get_or_create(
        provider='paystack', provider_event_id=kind + ':' + identity,
        defaults={'event_type': kind, 'payload': {'event': kind, 'identity': identity,
            'data': {field: data.get(field) for field in ('reference', 'invoice_code', 'subscription_code',
                'amount', 'period_start', 'period_end', 'status', 'paid')},
            'subscription_code': (data.get('subscription') or {}).get('subscription_code')
                if isinstance(data.get('subscription'), dict) else None}},
    )
    if event.processed_at:
        return False
    try:
        with transaction.atomic():
            event = BillingWebhookEvent.objects.select_for_update().get(pk=event.pk)
            if event.processed_at:
                return False
            _process_event(kind, data)
            event.processed_at, event.processing_error = timezone.now(), ''
            event.save(update_fields=['processed_at', 'processing_error'])
    except Exception as exc:
        BillingWebhookEvent.objects.filter(pk=event.pk).update(processing_error=str(exc)[:500])
        raise
    return True
