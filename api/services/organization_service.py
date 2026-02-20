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
    Returns system-admin-safe organization dashboard view.
    """

    subscription = OrganizationSubscription.objects.filter(
        organization=org
    ).select_related("plan").first()

    admins = OrganizationUsers.objects.filter(
        organization=org,
        is_active=True
    ).select_related("user")

    primary_admin = admins.first()

    # ---- Derived Metrics ----
    user_count = OrganizationUsers.objects.filter(
        organization=org
    ).count()

    unit_count = org.units.count() if hasattr(org, "units") else 0

    audience_count = getattr(org, "audience_count", 0)

    # ---- Build Response ----
    return {
        "organizational_info": {
            "name": org.name,
            "official_email": org.official_email,
            "organization_type": org.organization_type,
            "industry_sector": org.industry_sector,
            "subdomain": org.subdomain,
            "country": org.country,
            "city": org.city,
            "amount_of_users": user_count,
            "number_of_units": unit_count,
            "number_of_audiences": audience_count,
        },
        "admin_info": {
            "username": primary_admin.user.username if primary_admin else None,
            "email": primary_admin.user.email if primary_admin else None,
            "account_status": org.status,
            "access_level": "Primary admin" if primary_admin else None,
        },
        "billing_info": {
            "plan": subscription.plan.plan if subscription else None,
            "amount": subscription.plan.price if subscription else None,
            "next_due_date": (
                subscription.next_billing_date if subscription else None
            ),
            "trial_ends_at": (
                subscription.trial_ends_at if subscription else None
            )
        }
    }


# ============================================================
# CREATE ORGANIZATION
# ============================================================

@transaction.atomic
def create_organization(serializer, request_user):
    """
    Creates:
    - Organization
    - Default subscription (free plan)
    - Primary admin user
    - Admin organization mapping
    """

    request = serializer.context.get("request")
    data = request.data

    admin_first_name = data.get("first_name")
    admin_last_name = data.get("last_name")
    admin_email = data.get("email")
    admin_password = data.get("password")
    selected_plan = data.get("plan", "free").lower()

    # Validate plan
    plan_obj = Plan.objects.filter(plan=selected_plan, is_active=True).first()
    if not plan_obj:
        raise Exception(f"Plan '{selected_plan}' not found or inactive")

    # Prevent duplicate admin
    from django.contrib.auth import get_user_model
    User = get_user_model()

    if User.objects.filter(email=admin_email).exists():
        raise Exception("Admin email already exists")

    # Create organization
    organization = serializer.save(status="active")

    # Create subscription
    OrganizationSubscription.objects.create(
        organization=organization,
        plan=plan_obj,
        status="active",
        trial_ends_at=timezone.now() + timezone.timedelta(days=14)
    )

    # Create primary admin user
    admin_user = User.objects.create_user(
        email=admin_email,
        password=admin_password,
        first_name=admin_first_name,
        last_name=admin_last_name,
        is_active=True
    )

    # Link admin to organization
    OrganizationUsers.objects.create(
        organization=organization,
        user=admin_user,
        role="primary_admin",
        is_active=True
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

    request = serializer.context.get("request")
    new_plan_name = request.data.get("plan")

    # Save org changes
    serializer.save()

    # Handle plan change
    if new_plan_name:
        new_plan = Plan.objects.filter(
            plan=new_plan_name.lower(),
            is_active=True
        ).first()

        if not new_plan:
            raise Exception("Invalid or inactive plan selected")

        subscription = OrganizationSubscription.objects.filter(
            organization=org
        ).first()

        if subscription and subscription.plan != new_plan:
            subscription.plan = new_plan
            subscription.save()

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
