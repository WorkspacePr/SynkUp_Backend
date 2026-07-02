from django.db import migrations
from django.utils import timezone


STEP_DEFINITIONS = [
    ("organization_profile", 1, True),
    ("primary_admin", 2, True),
    ("plan_selection", 3, True),
    ("review_details", 4, True),
    ("unit_setup", 5, True),
    ("admin_invites", 6, False),
    ("audience_setup", 7, False),
    ("launch", 8, True),
]


def seed_existing_onboarding(apps, schema_editor):
    OrganizationOnboarding = apps.get_model("api", "OrganizationOnboarding")
    OrganizationOnboardingStep = apps.get_model("api", "OrganizationOnboardingStep")
    Organizations = apps.get_model("api", "Organizations")
    OrganizationUsers = apps.get_model("api", "OrganizationUsers")
    OrganizationSubscription = apps.get_model("api", "OrganizationSubscription")

    now = timezone.now()

    for organization in Organizations.objects.all():
        primary_membership = OrganizationUsers.objects.filter(
            organization=organization,
            membership_status="active",
            is_active=True,
            is_primary_admin=True,
        ).first() or OrganizationUsers.objects.filter(
            organization=organization,
            membership_status="active",
            is_active=True,
        ).first()

        started_by = primary_membership.user if primary_membership else None
        onboarding, _ = OrganizationOnboarding.objects.get_or_create(
            organization=organization,
            defaults={
                "status": "in_progress",
                "started_by": started_by,
                "started_at": now,
                "metadata": {},
            }
        )

        if onboarding.started_at is None:
            onboarding.started_at = now
        if onboarding.started_by_id is None and started_by is not None:
            onboarding.started_by = started_by
        onboarding.status = "in_progress"
        onboarding.save()

        for step_key, order, required in STEP_DEFINITIONS:
            step, _ = OrganizationOnboardingStep.objects.get_or_create(
                onboarding=onboarding,
                organization=organization,
                step_key=step_key,
                defaults={
                    "status": "pending",
                    "order": order,
                    "required": required,
                    "metadata": {},
                }
            )

            if step_key in {"organization_profile", "primary_admin"} and started_by:
                step.status = "completed"
                step.completed_by = started_by
                step.completed_at = step.completed_at or now
                step.save(update_fields=["status", "completed_by", "completed_at", "updated_at"])

            if (
                step_key == "plan_selection" and
                OrganizationSubscription.objects.filter(
                    organization=organization,
                    plan__isnull=False
                ).exists()
            ):
                step.status = "completed"
                step.completed_by = started_by
                step.completed_at = step.completed_at or now
                step.save(update_fields=["status", "completed_by", "completed_at", "updated_at"])

        next_step = onboarding.steps.exclude(status="completed").order_by("order").values_list("step_key", flat=True).first()
        onboarding.current_step = next_step
        onboarding.save(update_fields=["current_step", "updated_at"])


class Migration(migrations.Migration):

    dependencies = [
        ("api", "0007_organizationonboarding_organizationonboardingstep"),
    ]

    operations = [
        migrations.RunPython(seed_existing_onboarding, migrations.RunPython.noop),
    ]
