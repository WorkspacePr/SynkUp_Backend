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

    try:
        plan = Plan.objects.get(plan=plan_id, is_active=True)
    except Plan.DoesNotExist:
        return {"error": "Active plan not found"}, 404

    subscription, created = OrganizationSubscription.objects.update_or_create(
        organization=organization,
        defaults={
            "plan": plan,
            "status": "active",
            "next_billing_date": timezone.now()
        }
    )

    return {
        "subscription": subscription,
        "action": "created" if created else "updated",
        "message": (
            "Organization subscription created successfully"
            if created
            else "Organization subscription updated successfully"
        ),
    }, 201 if created else 200


def cancel_subscription(subscription):
    subscription.status = 'cancelled'
    subscription.save(update_fields=['status'])
    return {"message": "Subscription cancelled successfully"}, 200


def get_organization_access(user, organization):
    if not organization:
        return {"access": False, "reason": "Organization not found"}, 404

    if not ensure_active_membership(user, organization):
        return {
            "access": False,
            "reason": "User is not an active member of this organization"
        }, 200

    subscription = OrganizationSubscription.objects.filter(
        organization=organization,
        status='active'
    ).select_related('plan').first()

    if not subscription:
        return {
            "access": False,
            "reason": "No active subscription"
        }, 200

    if subscription.trial_ends_at and subscription.trial_ends_at < timezone.now():
        return {
            "access": False,
            "reason": "Trial expired"
        }, 200

    return {
        "access": True,
        "reason": "Access granted",
        "plan": subscription.plan.plan if subscription.plan else None,
        "status": subscription.status
    }, 200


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
    if not payment_method:
        return {"error": "payment_method is required"}, 400

    billing.payment_status = 'paid'
    billing.payment_method = payment_method
    billing.last_payment_date = timezone.now().isoformat()

    subscription = OrganizationSubscription.objects.filter(
        organization=billing.organization
    ).first()

    if subscription:
        subscription.status = 'active'
        subscription.next_billing_date = timezone.now()
        subscription.save(update_fields=['status', 'next_billing_date'])

    billing.save()

    return {"message": "Payment processed successfully"}, 200
