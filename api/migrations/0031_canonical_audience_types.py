from django.db import migrations, models


CANONICAL_AUDIENCE_TYPES = (
    ("class", "Class"),
    ("department", "Department"),
    ("team", "Team"),
    ("service_group", "Service Group"),
    ("event_group", "Event Group"),
    ("cohort", "Cohort"),
    ("unit_group", "Unit Group"),
    ("other", "Other"),
)


def forwards(apps, schema_editor):
    OrganizationAudience = apps.get_model("api", "OrganizationAudience")
    ReferenceCategory = apps.get_model("api", "ReferenceCategory")
    ReferenceItem = apps.get_model("api", "ReferenceItem")

    OrganizationAudience.objects.filter(audience_type="service").update(
        audience_type="service_group"
    )

    category, _ = ReferenceCategory.objects.update_or_create(
        code="audience_type",
        defaults={
            "name": "Audience Type",
            "is_active": True,
            "sort_order": 5,
        },
    )
    for sort_order, (code, label) in enumerate(CANONICAL_AUDIENCE_TYPES, start=1):
        ReferenceItem.objects.update_or_create(
            category=category,
            code=code,
            defaults={
                "label": label,
                "is_active": True,
                "sort_order": sort_order,
            },
        )

    # Retain historical or custom rows for auditability, but expose and accept
    # only the canonical catalogue after this migration.
    canonical_codes = [code for code, _label in CANONICAL_AUDIENCE_TYPES]
    ReferenceItem.objects.filter(category=category).exclude(
        code__in=canonical_codes
    ).update(is_active=False)


def backwards(apps, schema_editor):
    OrganizationAudience = apps.get_model("api", "OrganizationAudience")
    ReferenceCategory = apps.get_model("api", "ReferenceCategory")
    ReferenceItem = apps.get_model("api", "ReferenceItem")

    OrganizationAudience.objects.filter(audience_type="service_group").update(
        audience_type="service"
    )
    category = ReferenceCategory.objects.filter(code="audience_type").first()
    if category is not None:
        ReferenceItem.objects.filter(category=category, code="service").update(
            is_active=True
        )


class Migration(migrations.Migration):
    dependencies = [
        ("api", "0030_session_attendance_mvp"),
    ]

    operations = [
        migrations.AlterField(
            model_name="organizationaudience",
            name="audience_type",
            field=models.CharField(max_length=50),
        ),
        migrations.RunPython(forwards, backwards),
    ]
