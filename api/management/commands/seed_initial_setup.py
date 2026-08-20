from datetime import timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone
from django.utils.text import slugify

from api.models import (
    Modules,
    OrganizationRole,
    OrganizationModules,
    OrganizationOnboarding,
    Organizations,
    OrganizationSubscription,
    OrganizationUserRole,
    OrganizationUsers,
    Plan,
    PlatformRole,
    PlatformUserRole,
    Users,
)
from api.services.onboarding_service import initialize_onboarding_for_organization
from api.services.reference_data_service import seed_default_reference_data


ADMIN_EMAILS = [
    # "brasenekhator@gmail.com",
    "tamaratarealegbe@gmail.com",
    # "emmandurue@gmail.com",
    "favour.osunbor12469@gmail.com",
    "mineokah8@gmail.com",
    # "emumejaye2013@gmail.com",
]

DEFAULT_PASSWORD = "12345678"

MODULE_DEFINITIONS = [
    {
        "module_id": 1,
        "module_name": "Attendance",
        "description": "Attendance tracking and session management.",
    },
    {
        "module_id": 2,
        "module_name": "Billing",
        "description": "Subscription billing, invoicing, and payment tracking.",
    },
    {
        "module_id": 3,
        "module_name": "Reports",
        "description": "Organization analytics and downloadable reports.",
    },
    {
        "module_id": 4,
        "module_name": "Notifications",
        "description": "System and organization notification workflows.",
    },
    {
        "module_id": 5,
        "module_name": "User Management",
        "description": "Organization users, audience groups, and access control.",
    },
    {
        "module_id": 6,
        "module_name": "Settings",
        "description": "Organization configuration and system preferences.",
    },
]

PLAN_DEFINITIONS = [
    {
        "plan": "free_trial",
        "amount_monthly": Decimal("0.00"),
        "amount_yearly": Decimal("0.00"),
        "max_units_allowed": 3,
        "max_users_allowed": 25,
        "module_ids": [1, 3, 4, 5],
    },
    {
        "plan": "starter",
        "amount_monthly": Decimal("15000.00"),
        "amount_yearly": Decimal("150000.00"),
        "max_units_allowed": 3,
        "max_users_allowed": 25,
        "module_ids": [1, 3, 4, 5],
    },
    {
        "plan": "growth",
        "amount_monthly": Decimal("35000.00"),
        "amount_yearly": Decimal("350000.00"),
        "max_units_allowed": 10,
        "max_users_allowed": 100,
        "module_ids": [1, 2, 3, 4, 5, 6],
    },
    {
        "plan": "enterprise",
        "amount_monthly": Decimal("75000.00"),
        "amount_yearly": Decimal("750000.00"),
        "max_units_allowed": 100,
        "max_users_allowed": 1000,
        "module_ids": [1, 2, 3, 4, 5, 6],
    },
]

ORGANIZATION_DETAILS = {
    "name": "SyncUp Demo Organization",
    "slug": "syncup-demo-organization",
    "subdomain": "syncup-demo",
    "official_email": "admin@syncup-demo.com",
    "organization_type": "Business",
    "industry_sector": "Technology",
    "country": "Nigeria",
    "city": "Lagos",
    "status": "active",
}


class Command(BaseCommand):
    help = (
        "Seeds core modules, plans, a demo organization, subscription, "
        "and admin users."
    )

    @transaction.atomic
    def handle(self, *args, **options):
        seed_default_reference_data()
        modules = self._seed_modules()
        plans = self._seed_plans(modules)
        organization = self._seed_organization()
        self._seed_subscription(organization, plans["enterprise"])
        self._seed_organization_modules(organization, plans["enterprise"])
        self._seed_platform_roles()
        users = self._seed_admin_users(organization)

        self.stdout.write(
            self.style.SUCCESS(
                "Seed completed successfully: "
                f"{len(modules)} modules, {len(plans)} plans, "
                f"1 organization, {len(users)} admin users."
            )
        )

    def _seed_modules(self):
        modules = []
        for definition in MODULE_DEFINITIONS:
            module, _ = Modules.objects.update_or_create(
                module_id=definition["module_id"],
                defaults={
                    "module_name": definition["module_name"],
                    "description": definition["description"],
                    "is_active": True,
                },
            )
            modules.append(module)
        return modules

    def _seed_plans(self, modules):
        modules_by_id = {module.module_id: module for module in modules}
        plans = {}

        for definition in PLAN_DEFINITIONS:
            module_ids = definition["module_ids"]
            plan_defaults = {
                "amount_monthly": definition["amount_monthly"],
                "amount_yearly": definition["amount_yearly"],
                "max_units_allowed": definition["max_units_allowed"],
                "max_users_allowed": definition["max_users_allowed"],
                "is_active": True,
            }
            plan, _ = Plan.objects.update_or_create(
                plan=definition["plan"],
                defaults=plan_defaults,
            )
            plan.modules.set([modules_by_id[module_id] for module_id in module_ids])
            plans[plan.plan] = plan

        return plans

    def _seed_organization(self):
        return Organizations.objects.update_or_create(
            subdomain=ORGANIZATION_DETAILS["subdomain"],
            defaults=ORGANIZATION_DETAILS,
        )[0]

    def _seed_subscription(self, organization, plan):
        OrganizationSubscription.objects.update_or_create(
            organization=organization,
            defaults={
                "plan": plan,
                "status": "active",
                "trial_ends_at": timezone.now() + timedelta(days=14),
                "next_billing_date": timezone.now() + timedelta(days=30),
            },
        )

    def _seed_organization_modules(self, organization, plan):
        for module in plan.modules.all():
            OrganizationModules.objects.update_or_create(
                organization=organization,
                module=module,
                defaults={
                    "is_enabled": True,
                    "config_json": {"seeded": True},
                },
            )

    def _seed_admin_users(self, organization):
        super_admin_role, _ = OrganizationRole.objects.get_or_create(
            organization=organization,
            name="Super Admin",
            defaults={"permissions": {}},
        )
        users = []
        primary_user = None
        for index, email in enumerate(ADMIN_EMAILS):
            first_name, last_name = self._name_parts_from_email(email)
            user, created = Users.objects.get_or_create(
                email=email,
                defaults={
                    "username": self._build_unique_username(email),
                    "first_name": first_name,
                    "last_name": last_name,
                    "is_active": True,
                    "is_verified": True,
                    "is_staff": True,
                    "is_superuser": True,
                },
            )

            if not created:
                user.first_name = first_name
                user.last_name = last_name
                user.is_active = True
                user.is_verified = True
                user.is_staff = True
                user.is_superuser = True
                if not user.username:
                    user.username = self._build_unique_username(email, exclude_user_id=user.user_id)
                user.save()

            user.set_password(DEFAULT_PASSWORD)
            user.save(update_fields=["password"])

            OrganizationUsers.objects.update_or_create(
                organization=organization,
                user=user,
                defaults={
                    "is_active": True,
                    "membership_status": "active",
                    "membership_type": "owner" if index == 0 else "admin",
                    "is_primary_admin": index == 0,
                    "joined_at": timezone.now(),
                    "invited_at": timezone.now(),
                    "accepted_at": timezone.now(),
                },
            )
            OrganizationUserRole.objects.get_or_create(
                organization=organization,
                user=user,
                role=super_admin_role,
            )
            PlatformUserRole.objects.get_or_create(
                user=user,
                role=PlatformRole.objects.get(name="System Admin"),
            )
            if primary_user is None:
                primary_user = user
            users.append(user)

        if primary_user:
            initialize_onboarding_for_organization(organization, primary_user)
            OrganizationOnboarding.objects.filter(organization=organization).update(
                metadata={"seeded": True}
            )

        return users

    def _seed_platform_roles(self):
        for role_name in [
            "System Admin",
            "Developer",
            "Support Engineer",
            "Operations",
        ]:
            PlatformRole.objects.get_or_create(name=role_name)

    def _build_unique_username(self, email, exclude_user_id=None):
        base_username = slugify(email.split("@")[0]).replace("-", ".")
        if not base_username:
            base_username = "admin.user"

        username = base_username
        counter = 2

        while Users.objects.exclude(user_id=exclude_user_id).filter(username=username).exists():
            username = f"{base_username}{counter}"
            counter += 1

        return username

    def _name_parts_from_email(self, email):
        local_part = email.split("@")[0].replace(".", " ").replace("_", " ")
        parts = [part for part in local_part.split() if part]
        if not parts:
            return "Admin", "User"

        if len(parts) == 1:
            return parts[0].title(), "Admin"

        return parts[0].title(), " ".join(part.title() for part in parts[1:])
