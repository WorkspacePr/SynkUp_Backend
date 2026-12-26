"""
Subscription Service Layer

Contains business logic for organization subscriptions
and organization subscription access checks.
"""

from django.utils import timezone

from api.models import (
    OrganizationSubscription,
    Organizations,
    Plan,
    OrganizationUsers,
    Billing,
)
from api.permissions import (
    user_can_manage_billing,
    ensure_active_membership,
)


def get_user_organization_ids(user):
    return OrganizationUsers.objects.filter(
        user=user,
        is_active=True,
        membership_status='active'
    ).values_list('organization_id', flat=True)


def get_user_subscription_queryset(user):
    user_orgs = get_user_organization_ids(user)
    return OrganizationSubscription.objects.filter(
        organization_id__in=user_orgs
    ).select_related('organization', 'plan')


def create_or_update_subscription(user, organization, plan_id):
    if not organization:
        return {"error": "Organization not found"}, 404

    if not user_can_manage_billing(user, organization):
        return {"error": "You do not have permission to manage this subscription"}, 403

    return {"error": "Use verified Paystack checkout to activate a paid subscription.",
            "subscription_url": "/dashboard/subscription"}, 400


def cancel_subscription(subscription):
    if subscription.provider_subscription_code:
        from api.services.paystack_service import _call
        from urllib.parse import quote
        from rest_framework.exceptions import ValidationError
        provider = _call('GET', '/subscription/' + quote(subscription.provider_subscription_code, safe=''))
        if provider.get('subscription_code') != subscription.provider_subscription_code or not provider.get('email_token'):
            raise ValidationError('Provider subscription could not be confirmed for cancellation.')
        _call('POST', '/subscription/disable', {
            'code': subscription.provider_subscription_code, 'token': provider['email_token'],
        })
    subscription.cancel_at_period_end = True
    subscription.status = 'cancelled'
    subscription.save(update_fields=['status', 'cancel_at_period_end'])
    return {"message": "Subscription cancelled successfully"}, 200


def get_organization_access(user, organization):
    if not organization:
        return {"access": False, "reason": "Organization not found"}, 404

    if not ensure_active_membership(user, organization):
        return {
            "access": False,
            "reason": "User is not an active member of this organization"
        }, 200

    from api.services.plan_enforcement_service import check_subscription_can_write
    allowed, error = check_subscription_can_write(organization)
    return {"access": allowed, "reason": "Access granted" if allowed else error['message']}, 200


def get_current_subscription(user, organization):
    if not organization:
        return {"error": "Organization not found"}, 404

    if not ensure_active_membership(user, organization):
        return {"error": "Access denied"}, 403

    subscription = OrganizationSubscription.objects.filter(
        organization=organization
    ).select_related('plan', 'organization').first()

    if not subscription:
        return {"error": "Subscription not found"}, 404

    return subscription, 200


def get_user_billing_queryset(user):
    user_orgs = get_user_organization_ids(user)
    return Billing.objects.filter(
        organization_id__in=user_orgs
    )


def recalculate_plan_organization_count(plan):
    if not plan:
        return

    organization_count = Billing.objects.filter(
        plan=plan
    ).values('organization').distinct().count()

    if plan.organization_count != organization_count:
        plan.organization_count = organization_count
        plan.save(update_fields=['organization_count'])


def sync_plan_counts(*plans):
    seen = set()
    for plan in plans:
        if not plan:
            continue
        plan_key = getattr(plan, 'pk', None)
        if plan_key in seen:
            continue
        seen.add(plan_key)
        recalculate_plan_organization_count(plan)


def create_billing_record(serializer):
    billing = serializer.save()
    sync_plan_counts(billing.plan)
    return billing


def update_billing_record(serializer):
    old_plan = serializer.instance.plan if serializer.instance else None
    billing = serializer.save()
    sync_plan_counts(old_plan, billing.plan)
    return billing


def delete_billing_record(billing):
    old_plan = billing.plan
    billing.delete()
    sync_plan_counts(old_plan)


def process_billing_payment(billing, payment_method):
    return {"error": "Use Paystack payment verification; manual payment activation is unavailable.",
            "subscription_url": "/dashboard/subscription"}, 400
