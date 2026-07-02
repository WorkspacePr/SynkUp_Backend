from django.db import migrations


def mark_audience_setup_required(apps, schema_editor):
    OrganizationOnboardingStep = apps.get_model("api", "OrganizationOnboardingStep")
    OrganizationOnboardingStep.objects.filter(step_key="audience_setup").update(required=True)


def revert_audience_setup_required(apps, schema_editor):
    OrganizationOnboardingStep = apps.get_model("api", "OrganizationOnboardingStep")
    OrganizationOnboardingStep.objects.filter(step_key="audience_setup").update(required=False)


class Migration(migrations.Migration):

    dependencies = [
        ("api", "0013_organizationaudience_description_and_more"),
    ]

    operations = [
        migrations.RunPython(
            mark_audience_setup_required,
            revert_audience_setup_required,
        ),
    ]
