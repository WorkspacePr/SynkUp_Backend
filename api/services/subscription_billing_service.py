from decimal import Decimal

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError

from api.models import BillingWebhookEvent, Invoice, OrganizationPaymentMethod, Organizations, OrganizationSubscription, Plan
from api.services.subscription_provider import get_billing_provider
from api.services.trial_policy import access_plan


UNSAFE_PAYMENT_KEYS = {'number', 'card_number', 'cvc', 'cvv', 'security_code', 'track_data'}


def _safe_provider_payload(value):
    if isinstance(value, dict):
        return {key: _safe_provider_payload(item) for key, item in value.items() if str(key).lower() not in UNSAFE_PAYMENT_KEYS}
    if isinstance(value, list):
        return [_safe_provider_payload(item) for item in value]
    return value


def subscription_is_read_only(subscription):
    from api.services.plan_enforcement_service import _effective_subscription_status
    return _effective_subscription_status(subscription) not in {'trial', 'active', 'grace'}


def get_subscription_overview(organization):
    subscription = OrganizationSubscription.objects.filter(organization=organization).select_related('plan', 'pending_plan').first()
    if not subscription:
        raise NotFound('Subscription not found for this tenant.')
    plan = access_plan(subscription)
    active_users = organization.memberships.filter(is_active=True, membership_status='active').count()
    active_units = organization.units.filter(is_archived=False).count()
    cycle = subscription.billing_cycle
    amount = (Decimal('0') if subscription.status == 'trial' or not plan else
              plan.amount_yearly if cycle == 'annual' else plan.amount_monthly)
    if subscription.status == 'trial':
        renewal = (
            subscription.trial_ends_at
            or subscription.current_period_ends_at
            or subscription.next_billing_date
            or subscription.expires_at
        )
    else:
        renewal = subscription.current_period_ends_at or subscription.next_billing_date or subscription.expires_at
    return {
        'plan': plan.plan if plan else None,
        'status': subscription.status,
        'billing_cycle': cycle,
        'renewal_or_expiry_date': renewal,
        'trial_ends_at': subscription.trial_ends_at,
        'trial_started_at': subscription.trial_started_at,
        'grace_ends_at': subscription.grace_ends_at,
        'cancel_at_period_end': subscription.cancel_at_period_end,
        'amount': amount if plan else Decimal('0'),
        'currency': 'NGN',
        'usage': {
            'users': {'used': active_users, 'limit': plan.max_users_allowed if plan else 0},
            'units': {'used': active_units, 'limit': plan.max_units_allowed if plan else 0},
        },
        'feature_tier': plan.feature_tier if plan else None,
        'entitlements': plan.entitlements if plan else {},
        'read_only': subscription_is_read_only(subscription),
        'enforcement_state': 'read_only' if subscription_is_read_only(subscription) else 'normal',
        'limit_resolution': {
            'users_over_by': max(0, active_users - plan.max_users_allowed) if plan and plan.max_users_allowed else 0,
            'units_over_by': max(0, active_units - plan.max_units_allowed) if plan and plan.max_units_allowed else 0,
            'message': 'If usage exceeds a paid limit, archive units or deactivate members, or contact support to upgrade. Existing data is retained; capacity-increasing writes are blocked.',
        },
        'pending_change': {
            'plan': subscription.pending_plan_id,
            'billing_cycle': subscription.pending_billing_cycle,
            'effective_at': renewal,
        } if subscription.pending_plan_id or subscription.pending_billing_cycle else None,
    }


def list_catalog():
    preferred = {'basic': 0, 'pro': 1, 'enterprise': 2}
    plans = list(Plan.objects.filter(is_active=True, plan__in=preferred))
    plans.sort(key=lambda item: (preferred.get(item.plan.lower(), 99), item.plan))
    return [{
        'id': plan.plan,
        'name': plan.plan.replace('_', ' ').title(),
        'feature_tier': plan.feature_tier,
        'prices': {'monthly': plan.amount_monthly, 'annual': plan.amount_yearly, 'currency': 'NGN'},
        'limits': {'users': plan.max_users_allowed, 'units': plan.max_units_allowed},
        'entitlements': plan.entitlements,
    } for plan in plans]


def request_plan_change(organization, plan_id):
    subscription = OrganizationSubscription.objects.select_for_update().get(organization=organization)
    try:
        plan = Plan.objects.get(plan__iexact=plan_id, is_active=True)
    except Plan.DoesNotExist as exc:
        raise ValidationError({'plan': 'Active plan not found.'}) from exc
    if plan.plan not in {'basic', 'pro'}:
        raise ValidationError({'plan': 'Contact sales for Enterprise.'})
    validate_plan_capacity(organization, plan)
    subscription.pending_plan = plan
    subscription.save(update_fields=['pending_plan', 'updated_at'])
    return subscription


def validate_plan_capacity(organization, plan):
    """Resolve overage before charging; never delete data to fit a plan."""
    from api.services.plan_enforcement_service import get_usage_counts, PlanEnforcementError, _build_error
    usage = get_usage_counts(organization)
    for resource, used, limit in (
        ('users', usage['active_users'] + usage['pending_invites'], plan.max_users_allowed),
        ('units', usage['active_units'], plan.max_units_allowed),
    ):
        if limit and used > limit:
            raise PlanEnforcementError(_build_error(
                code='plan_limit_reached', message=f'Reduce active {resource} to {limit} or select a larger plan before checkout.',
                reason=f'{resource}_limit', current_usage=used, limit=limit,
                suggested_action='During trial, archive units, deactivate members or revoke pending invitations; otherwise contact support or select a larger plan.',
            ))


def request_cycle_change(organization, billing_cycle):
    subscription = OrganizationSubscription.objects.select_for_update().get(organization=organization)
    if subscription.billing_cycle == billing_cycle:
        raise ValidationError({'billing_cycle': 'Subscription already uses this billing cycle.'})
    subscription.pending_billing_cycle = billing_cycle
    subscription.save(update_fields=['pending_billing_cycle', 'updated_at'])
    return subscription


def setup_payment_method(organization, return_url=None):
    return get_billing_provider().create_payment_method_setup(organization, return_url=return_url)


@transaction.atomic
def process_webhook(raw_body, signature):
    provider = get_billing_provider()
    payload = _safe_provider_payload(provider.verify_webhook(raw_body, signature))
    event_id = str(payload.get('id') or '')
    event_type = str(payload.get('type') or '')
    if not event_id or not event_type:
        raise ValidationError('Webhook id and type are required.')
    event, created = BillingWebhookEvent.objects.get_or_create(
        provider=provider.name, provider_event_id=event_id,
        defaults={'event_type': event_type, 'payload': payload},
    )
    if not created or event.processed_at:
        return event, False
    data = payload.get('data') or {}
    organization_id = data.get('organization_id')
    organization = Organizations.objects.filter(pk=organization_id).first() if organization_id else None
    if event_type == 'payment_method.updated' and organization:
        safe = data.get('payment_method') or {}
        OrganizationPaymentMethod.objects.update_or_create(
            organization=organization,
            defaults={
                'provider': provider.name,
                'provider_customer_ref': str(data.get('customer_ref') or ''),
                'provider_payment_method_ref': str(safe.get('ref') or ''),
                'brand': str(safe.get('brand') or '')[:50],
                'last4': str(safe.get('last4') or '')[-4:],
                'expiry_month': safe.get('expiry_month'),
                'expiry_year': safe.get('expiry_year'),
            },
        )
    elif event_type == 'subscription.status_changed' and organization:
        status = data.get('status')
        if status in {'active', 'trial'}:
            raise ValidationError('Access activation requires verified Paystack payment.')
        valid = {choice[0] for choice in OrganizationSubscription.STATUS_CHOICES}
        if status in valid:
            OrganizationSubscription.objects.filter(organization=organization).update(status=status)
    elif event_type == 'invoice.updated' and organization:
        invoice = data.get('invoice') or {}
        Invoice.objects.update_or_create(
            provider_invoice_ref=str(invoice['ref']),
            defaults={
                'organization': organization,
                'subscription': OrganizationSubscription.objects.filter(organization=organization).first(),
                'provider': provider.name,
                'number': str(invoice.get('number') or ''),
                'status': invoice.get('status', 'open'),
                'currency': invoice.get('currency', 'NGN'),
                'amount_due': invoice.get('amount_due', 0),
                'amount_paid': invoice.get('amount_paid', 0),
                'issued_at': invoice.get('issued_at') or timezone.now(),
                'provider_download_url': invoice.get('download_url', ''),
                'provider_receipt_url': invoice.get('receipt_url', ''),
            },
        )
    event.processed_at = timezone.now()
    event.save(update_fields=['processed_at'])
    return event, True
