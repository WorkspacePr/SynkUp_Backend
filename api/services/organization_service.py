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
from rest_framework.exceptions import ValidationError

from api.models import (
    Organizations,
    OrganizationSubscription,
    OrganizationUsers,
    OrganizationModules,
    ActivityLogs,
    Plan,
    Users
)


def resolve_default_plan():
    """
    Returns the default active plan for organization subscriptions.
    Preference order:
    - free trial variants
    - free variants
    - first active plan
    """
    preferred_names = [
        "free trial",
        "free_trial",
        "free-trial",
        "free",
    ]

    for candidate in preferred_names:
        plan = Plan.objects.filter(plan=candidate, is_active=True).first()
        if plan:
            return plan

    return Plan.objects.filter(is_active=True).order_by("plan").first()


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

    queryset = Organizations.objects.exclude(status="deleted").order_by("-created_at")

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
        subscription = getattr(org, "organizationsubscription", None)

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

    audience_count = org.audiences.count() if hasattr(org, "audiences") else 0
    enabled_modules = OrganizationModules.objects.filter(
        organization=org,
        is_enabled=True
    ).select_related("module")

    # ---- Build Response ----
    default_plan = resolve_default_plan()
    resolved_plan = (
        subscription.plan.plan
        if subscription and subscription.plan
        else (default_plan.plan if default_plan else None)
    )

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
            "first_name": primary_admin.user.first_name if primary_admin else None,
            "last_name": primary_admin.user.last_name if primary_admin else None,
            "username": primary_admin.user.username if primary_admin else None,
            "email": primary_admin.user.email if primary_admin else None,
            "account_status": org.status,
            "access_level": "Primary admin" if primary_admin else None,
        },
        "billing_info": {
            "plan": resolved_plan,
            "amount_monthly": (
                subscription.plan.amount_monthly if subscription and subscription.plan else None
            ),
            "amount_yearly": (
                subscription.plan.amount_yearly if subscription and subscription.plan else None
            ),
            "next_due_date": (
                subscription.next_billing_date if subscription else None
            ),
            "trial_ends_at": (
                subscription.trial_ends_at if subscription else None
            )
        },
        "enabled_modules": [
            {
                "module_id": mod.module.module_id,
                "module_name": mod.module.module_name,
            }
            for mod in enabled_modules
            if mod.module
        ],
        "form_data": {
            "name": org.name,
            "official_email": org.official_email,
            "organization_type": org.organization_type,
            "industry_sector": org.industry_sector,
            "country": org.country,
            "city": org.city,
            "subdomain": org.subdomain,
            "plan": resolved_plan,
            "first_name": primary_admin.user.first_name if primary_admin else None,
            "last_name": primary_admin.user.last_name if primary_admin else None,
            "email": primary_admin.user.email if primary_admin else None,
        }
    }


# ============================================================
# CREATE ORGANIZATION
# ============================================================

@transaction.atomic
def create_organization(serializer, request_user, organization_status="active"):
    """
    Creates:
    - Organization
    - Default subscription (free plan)
    - Primary admin user
    - Admin organization mapping
    """

    data = serializer.validated_data

    admin_first_name = data["first_name"]
    admin_last_name = data["last_name"]
    admin_email = data["email"]
    admin_password = data["password"]
    plan_obj = data.get("plan_obj") or resolve_default_plan()
    if not plan_obj:
        raise ValidationError({
            "plan": "No active plan is available. Please create and activate a plan first."
        })

    # Create organization
    organization = Organizations.objects.create(
        name=data["name"],
        slug=data["slug"],
        subdomain=data["subdomain"],
        official_email=data["official_email"],
        organization_type=data["organization_type"],
        industry_sector=data["industry_sector"],
        country=data["country"],
        city=data["city"],
        status=organization_status,
    )

    # Create subscription
    OrganizationSubscription.objects.create(
        organization=organization,
        plan=plan_obj,
        status="active",
        trial_ends_at=timezone.now() + timezone.timedelta(days=14)
    )

    # Create primary admin user
    admin_user = Users.objects.create_user(
        email=admin_email,
        password=admin_password,
        username=build_unique_username(
            admin_first_name,
            admin_last_name,
            admin_email
        ),
        first_name=admin_first_name,
        last_name=admin_last_name,
        is_active=True
    )

    # Link admin to organization
    OrganizationUsers.objects.create(
        organization=organization,
        user=admin_user,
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

    data = serializer.validated_data

    org.name = data.get("name", org.name)
    org.slug = data.get("slug", org.slug)
    org.subdomain = data.get("subdomain", org.subdomain)
    org.official_email = data.get("official_email", org.official_email)
    org.organization_type = data.get("organization_type", org.organization_type)
    org.industry_sector = data.get("industry_sector", org.industry_sector)
    org.country = data.get("country", org.country)
    org.city = data.get("city", org.city)
    org.save()

    plan_obj = data.get("plan_obj") or resolve_default_plan()
    subscription_defaults = {
        "status": "active",
        "trial_ends_at": timezone.now() + timezone.timedelta(days=14),
        "plan": plan_obj,
    }

    subscription, _ = OrganizationSubscription.objects.get_or_create(
        organization=org,
        defaults=subscription_defaults
    )

    if plan_obj and subscription.plan != plan_obj:
        subscription.plan = plan_obj
        subscription.save(update_fields=["plan"])

    primary_admin = OrganizationUsers.objects.filter(
        organization=org,
        is_active=True
    ).select_related("user").first()

    if primary_admin:
        admin_user = primary_admin.user
        admin_user.email = data.get("email", admin_user.email)
        admin_user.first_name = data.get("first_name", admin_user.first_name)
        admin_user.last_name = data.get("last_name", admin_user.last_name)
        admin_user.username = build_unique_username(
            admin_user.first_name,
            admin_user.last_name,
            admin_user.email,
            exclude_user_id=admin_user.user_id
        )

        if data.get("password"):
            admin_user.set_password(data["password"])

        admin_user.save()

    ActivityLogs.objects.create(
        user=user,
        action=f"Edited organization {org.name}",
        log_type="organization",
        timestamp=timezone.now().isoformat()
    )

    return org


def build_unique_username(first_name, last_name, email, exclude_user_id=None):
    base_username = (
        f"{(first_name or '').strip()}.{(last_name or '').strip()}".strip(".")
    ).lower()
    base_username = base_username.replace(" ", ".")

    if not base_username:
        base_username = email.split("@")[0].lower()

    username = base_username
    counter = 2

    while Users.objects.exclude(user_id=exclude_user_id).filter(username=username).exists():
        username = f"{base_username}{counter}"
        counter += 1

    return username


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
