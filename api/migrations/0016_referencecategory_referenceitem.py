from django.db import migrations, models


REFERENCE_DATA = [
    {
        "code": "organization_type",
        "name": "Organization Type",
        "sort_order": 1,
        "items": [
            ("school", "School"),
            ("university", "University"),
            ("business", "Business"),
            ("church", "Church"),
            ("ngo", "NGO"),
            ("government", "Government"),
            ("other", "Other"),
        ],
    },
    {
        "code": "industry_sector",
        "name": "Industry Sector",
        "sort_order": 2,
        "items": [
            ("education", "Education"),
            ("technology", "Technology"),
            ("healthcare", "Healthcare"),
            ("finance", "Finance"),
            ("manufacturing", "Manufacturing"),
            ("retail", "Retail"),
            ("religious_organization", "Religious Organization"),
            ("nonprofit", "Nonprofit"),
            ("government", "Government"),
            ("other", "Other"),
        ],
    },
    {
        "code": "attendance_identifier",
        "name": "Attendance Identifier",
        "sort_order": 3,
        "items": [
            ("employee_id", "Employee ID"),
            ("staff_id", "Staff ID"),
            ("student_id", "Student ID"),
            ("matric_number", "Matric Number"),
            ("admission_number", "Admission Number"),
            ("registration_number", "Registration Number"),
            ("membership_id", "Membership ID"),
            ("service_number", "Service Number"),
            ("custom", "Custom"),
        ],
    },
    {
        "code": "unit_type",
        "name": "Unit Type",
        "sort_order": 4,
        "items": [
            ("campus", "Campus"),
            ("branch", "Branch"),
            ("office", "Office"),
            ("department", "Department"),
            ("subsidiary", "Subsidiary"),
            ("region", "Region"),
            ("location", "Location"),
            ("other", "Other"),
        ],
    },
    {
        "code": "audience_type",
        "name": "Audience Type",
        "sort_order": 5,
        "items": [
            ("class", "Class"),
            ("department", "Department"),
            ("team", "Team"),
            ("service_group", "Service Group"),
            ("event_group", "Event Group"),
            ("cohort", "Cohort"),
            ("unit_group", "Unit Group"),
            ("other", "Other"),
        ],
    },
    {
        "code": "country",
        "name": "Country",
        "sort_order": 6,
        "items": [
            ("nigeria", "Nigeria"),
            ("ghana", "Ghana"),
            ("kenya", "Kenya"),
            ("south_africa", "South Africa"),
            ("united_kingdom", "United Kingdom"),
            ("united_states", "United States"),
            ("canada", "Canada"),
            ("other", "Other"),
        ],
    },
    {
        "code": "timezone",
        "name": "Timezone",
        "sort_order": 7,
        "items": [
            ("Africa/Lagos", "Africa/Lagos"),
            ("Africa/Accra", "Africa/Accra"),
            ("Africa/Nairobi", "Africa/Nairobi"),
            ("Africa/Johannesburg", "Africa/Johannesburg"),
            ("Europe/London", "Europe/London"),
            ("America/New_York", "America/New_York"),
            ("America/Toronto", "America/Toronto"),
            ("UTC", "UTC"),
        ],
    },
]


def seed_reference_data(apps, schema_editor):
    ReferenceCategory = apps.get_model("api", "ReferenceCategory")
    ReferenceItem = apps.get_model("api", "ReferenceItem")

    for category_definition in REFERENCE_DATA:
        category, _ = ReferenceCategory.objects.update_or_create(
            code=category_definition["code"],
            defaults={
                "name": category_definition["name"],
                "description": category_definition.get("description"),
                "is_active": True,
                "sort_order": category_definition.get("sort_order", 0),
            },
        )

        for index, (code, label) in enumerate(category_definition["items"], start=1):
            ReferenceItem.objects.update_or_create(
                category=category,
                code=code,
                defaults={
                    "label": label,
                    "description": None,
                    "sort_order": index,
                    "is_active": True,
                    "metadata": {},
                },
            )


class Migration(migrations.Migration):

    dependencies = [
        ("api", "0015_organizationregistrationverification"),
    ]

    operations = [
        migrations.CreateModel(
            name="ReferenceCategory",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("code", models.CharField(max_length=100, unique=True)),
                ("name", models.CharField(max_length=255)),
                ("description", models.TextField(blank=True, null=True)),
                ("is_active", models.BooleanField(default=True)),
                ("sort_order", models.PositiveIntegerField(default=0)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "db_table": "reference_categories",
                "ordering": ["sort_order", "name"],
            },
        ),
        migrations.CreateModel(
            name="ReferenceItem",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("code", models.CharField(max_length=100)),
                ("label", models.CharField(max_length=255)),
                ("description", models.TextField(blank=True, null=True)),
                ("sort_order", models.PositiveIntegerField(default=0)),
                ("is_active", models.BooleanField(default=True)),
                ("metadata", models.JSONField(blank=True, default=dict)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("category", models.ForeignKey(on_delete=models.deletion.CASCADE, related_name="items", to="api.referencecategory")),
            ],
            options={
                "db_table": "reference_items",
                "ordering": ["sort_order", "label"],
                "unique_together": {("category", "code")},
            },
        ),
        migrations.RunPython(seed_reference_data, migrations.RunPython.noop),
    ]
