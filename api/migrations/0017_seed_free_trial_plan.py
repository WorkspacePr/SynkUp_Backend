from decimal import Decimal

from django.db import migrations


FREE_TRIAL_MODULE_IDS = [1, 3, 4, 5]


def seed_free_trial_plan(apps, schema_editor):
    Plan = apps.get_model("api", "Plan")
    Modules = apps.get_model("api", "Modules")
    PlanModule = apps.get_model("api", "PlanModule")

    free_trial_plan, _ = Plan.objects.update_or_create(
        plan="free_trial",
        defaults={
            "amount_monthly": Decimal("0.00"),
            "amount_yearly": Decimal("0.00"),
            "max_units_allowed": 3,
            "max_users_allowed": 25,
            "is_active": True,
        },
    )

    modules = Modules.objects.filter(module_id__in=FREE_TRIAL_MODULE_IDS)
    for module in modules:
        PlanModule.objects.update_or_create(
            plan=free_trial_plan,
            module=module,
            defaults={"is_enabled_by_default": True},
        )


class Migration(migrations.Migration):

    dependencies = [
        ("api", "0016_referencecategory_referenceitem"),
    ]

    operations = [
        migrations.RunPython(seed_free_trial_plan, migrations.RunPython.noop),
    ]
