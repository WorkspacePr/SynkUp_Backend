"""
Organization Service Layer

Handles:
- Listing organizations
- Retrieving organization details
- Creating organizations
- Updating organizations
- Changing organization status
- Soft deleting organizations

Contains business logic only.
Views should call these functions and return responses.
"""

from django.utils import timezone
from django.db import transaction
from django.db.models import Q

from api.models import (
    Organizations,
    OrganizationSubscription,
    OrganizationUsers,
    OrganizationModules,
    ActivityLogs,
    Plan
)


# ============================================================
# HELPERS
# ============================================================

def can_transition(current, new):
    """
    Validates allowed status transitions
    for organization lifecycle.
    """

    allowed = {
        "trial": ["active", "deleted"],
        "active": ["suspended", "expired", "deleted"],
        "suspended": ["active", "deleted"],
        "expired": ["active", "deleted"],
    }

    return new in allowed.get(current, [])


def get_filtered_organizations(params):
    """
    Returns filtered queryset.
    Supports:
    - search
    - status
    - plan
    """

    search = params.get("search")
    status_filter = params.get("status")
    plan_filter = params.get("plan")

    queryset = Organizations.objects.all().order_by("-created_at")

    if search:
        queryset = queryset.filter(
            Q(name__icontains=search) |
            Q(subdomain__icontains=search)
        )

    if status_filter:
        queryset = queryset.filter(status=status_filter)

    if plan_filter:
        queryset = queryset.filter(
            organizationsubscription__plan__plan=plan_filter
        )

    return queryset.distinct()

# ============================================================
# LIST ORGANIZATIONS
# ============================================================


def list_organizations(params):
    search = params.get("search")
    status_filter = params.get("status")
    plan_filter = params.get("plan")

    queryset = Organizations.objects.select_related().prefetch_related(
        "organizationsubscription_set__plan"
    ).order_by("-created_at")

    if search:
        queryset = queryset.filter(
            Q(name__icontains=search) |
            Q(subdomain__icontains=search)
        )

    if status_filter:
        queryset = queryset.filter(status=status_filter)

    if plan_filter:
        queryset = queryset.filter(
            organizationsubscription__plan__plan=plan_filter
        )

    data = []

    for org in queryset:
        subscription = org.organizationsubscription_set.first()

        data.append({
            "id": org.organization_id,
            "name": org.name,
            "subdomain": org.subdomain,
            "status": org.status,
            "plan": (
                subscription.plan.plan
                if subscription and subscription.plan
                else None
            ),
            "created_at": org.created_at
        })

    return data

# ============================================================
# RETRIEVE ORGANIZATION DETAILS
# ============================================================


def retrieve_organization(org):
    """
    Returns detailed organization information including:
    - Billing info
    - Active admins
    - Enabled modules
    """

    subscription = OrganizationSubscription.objects.filter(
        organization=org
    ).select_related("plan").first()

    admins = OrganizationUsers.objects.filter(
        organization=org,
        is_active=True
    ).select_related("user")

    modules = OrganizationModules.objects.filter(
        organization=org
    ).select_related("module")

    return {
        "organization": org,
        "billing": {
            "plan": (
                subscription.plan.plan
                if subscription and subscription.plan
                else None
            ),
            "status": subscription.status if subscription else None,
            "trial_ends_at": (
                subscription.trial_ends_at if subscription else None
            ),
            "next_billing_date": (
                subscription.next_billing_date if subscription else None
            ),
        },
        "admins": [
            {
                "user_id": admin.user.user_id,
                "email": admin.user.email,
                "is_active": admin.is_active
            }
            for admin in admins
        ],
        "modules": [
            {
                "module": mod.module.name,
                "enabled": mod.is_enabled
            }
            for mod in modules
        ]
    }


# ============================================================
# CREATE ORGANIZATION
# ============================================================

@transaction.atomic
def create_organization(serializer, request_user):
    """
    Creates a new organization and assigns:
    - Default 'free' plan
    - Active subscription
    - 14-day trial period
    """

    organization = serializer.save(status="active")

    # Fetch default plan
    default_plan = Plan.objects.filter(plan="free").first()
    if not default_plan:
        raise Exception("Default free plan not found")

    # Create subscription
    OrganizationSubscription.objects.create(
        organization=organization,
        plan=default_plan,
        status="active",
        trial_ends_at=timezone.now() + timezone.timedelta(days=14)
    )

    # Log activity
    ActivityLogs.objects.create(
        user=request_user,
        action=f"System Admin created organization {organization.name}",
        log_type="organization",
        timestamp=timezone.now().isoformat()
    )

    return organization


# ============================================================
# UPDATE ORGANIZATION
# ============================================================

def update_organization(serializer, org, user):
    """
    Updates organization details.
    """

    serializer.save()

    ActivityLogs.objects.create(
        user=user,
        action=f"Edited organization {org.name}",
        log_type="organization",
        timestamp=timezone.now().isoformat()
    )

    return org


# ============================================================
# CHANGE ORGANIZATION STATUS
# ============================================================

def change_organization_status(org, new_status, user):
    """
    Changes organization lifecycle status
    if transition is allowed.
    """

    if not can_transition(org.status, new_status):
        return {
            "error": f"Cannot transition from {org.status} to {new_status}"
        }, 400

    org.status = new_status
    org.save()

    ActivityLogs.objects.create(
        user=user,
        action=f"Changed organization {org.name} status to {new_status}",
        log_type="organization",
        timestamp=timezone.now().isoformat()
    )

    return {"message": f"Organization {new_status}"}, 200


# ============================================================
# SOFT DELETE ORGANIZATION
# ============================================================

def delete_organization(org, user):
    """
    Soft deletes an organization
    by setting status to 'deleted'.
    """

    if org.status == "deleted":
        return {"error": "Already deleted"}, 400

    org.status = "deleted"
    org.save()

    ActivityLogs.objects.create(
        user=user,
        action=f"Scheduled deletion for organization {org.name}",
        log_type="organization",
        timestamp=timezone.now().isoformat()
    )

    return {"message": "Organization marked for deletion"}, 200
