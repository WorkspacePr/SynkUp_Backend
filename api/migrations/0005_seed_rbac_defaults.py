from django.db import migrations
from django.utils import timezone


PLATFORM_ROLES = [
    "System Admin",
    "Developer",
    "Support Engineer",
    "Operations",
]

TENANT_ROLES = [
    "Super Admin",
    "Unit Admin",
    "Audience Admin",
    "Read-Only Admin",
    "Member",
]


def seed_rbac_defaults(apps, schema_editor):
    PlatformRole = apps.get_model("api", "PlatformRole")
    PlatformUserRole = apps.get_model("api", "PlatformUserRole")
    OrganizationRole = apps.get_model("api", "OrganizationRole")
    OrganizationUserRole = apps.get_model("api", "OrganizationUserRole")
    OrganizationUsers = apps.get_model("api", "OrganizationUsers")
    Organizations = apps.get_model("api", "Organizations")
    Users = apps.get_model("api", "Users")

    now = timezone.now()

    platform_roles = {}
    for role_name in PLATFORM_ROLES:
        platform_roles[role_name], _ = PlatformRole.objects.get_or_create(
            name=role_name
        )

    system_admin_role = platform_roles["System Admin"]
    for user in Users.objects.filter(is_superuser=True):
        PlatformUserRole.objects.get_or_create(
            user=user,
            role=system_admin_role
        )

    for organization in Organizations.objects.all():
        org_roles = {}
        for role_name in TENANT_ROLES:
            org_roles[role_name], _ = OrganizationRole.objects.get_or_create(
                organization=organization,
                name=role_name,
                defaults={"permissions": {}}
            )

        memberships = list(
            OrganizationUsers.objects.filter(organization=organization).order_by("id")
        )
        active_memberships = [m for m in memberships if m.is_active]
        designated_primary = None

        for membership in memberships:
            membership.membership_status = "active" if membership.is_active else "removed"
            if membership.membership_status == "active":
                membership.accepted_at = membership.accepted_at or now
                membership.joined_at = membership.joined_at or now
                membership.invited_at = membership.invited_at or membership.accepted_at
            membership.membership_type = membership.membership_type or "member"

            if membership.is_primary_admin and membership.membership_status == "active":
                designated_primary = membership

        if not designated_primary and active_memberships:
            designated_primary = active_memberships[0]

        for membership in memberships:
            if designated_primary and membership.pk == designated_primary.pk:
                membership.is_primary_admin = True
                membership.membership_type = "owner"
            elif membership.membership_status != "active":
                membership.is_primary_admin = False

            membership.save(
                update_fields=[
                    "membership_status",
                    "membership_type",
                    "is_primary_admin",
                    "accepted_at",
                    "joined_at",
                    "invited_at",
                ]
            )

            if membership.membership_status != "active":
                continue

            target_role = (
                org_roles["Super Admin"]
                if membership.is_primary_admin
                else org_roles["Member"]
            )
            OrganizationUserRole.objects.get_or_create(
                organization=organization,
                user_id=membership.user_id,
                role=target_role,
            )


def reverse_seed_rbac_defaults(apps, schema_editor):
    PlatformUserRole = apps.get_model("api", "PlatformUserRole")
    PlatformRole = apps.get_model("api", "PlatformRole")

    PlatformUserRole.objects.all().delete()
    PlatformRole.objects.filter(name__in=PLATFORM_ROLES).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("api", "0004_organizationpermission_platformpermission_and_more"),
    ]

    operations = [
        migrations.RunPython(seed_rbac_defaults, reverse_seed_rbac_defaults),
    ]
