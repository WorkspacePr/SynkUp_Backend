from django.db import transaction
from django.db.models import Q
from django.utils.text import slugify

from api.models import ReferenceCategory, ReferenceItem


DEFAULT_REFERENCE_DATA = [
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


def _normalize_reference_value(value):
    return (value or "").strip()


def _canonical_reference_key(value):
    normalized = _normalize_reference_value(value)
    if not normalized:
        return ""
    if "/" in normalized:
        return normalized.lower()
    return slugify(normalized).replace("-", "_").lower()


def get_reference_data(categories=None):
    queryset = ReferenceCategory.objects.filter(is_active=True)
    if categories:
        queryset = queryset.filter(code__in=categories)

    queryset = queryset.prefetch_related("items").order_by("sort_order", "name")
    payload = {}
    for category in queryset:
        items = category.items.filter(is_active=True).order_by("sort_order", "label")
        payload[category.code] = [
            {
                "code": item.code,
                "label": item.label,
                "description": item.description,
                "metadata": item.metadata,
                "sort_order": item.sort_order,
            }
            for item in items
        ]
    return payload


def get_reference_category(category_code):
    return ReferenceCategory.objects.filter(
        code=category_code,
        is_active=True,
    ).prefetch_related("items").first()


def validate_reference_code(
    category_code,
    value,
    *,
    allow_blank=False,
    return_normalized=False,
    return_field="code",
    require_category=False,
):
    normalized = _normalize_reference_value(value)
    if not normalized:
        if allow_blank:
            return "" if return_normalized else True
        return None if return_normalized else False

    category = get_reference_category(category_code)
    if not category:
        if require_category:
            return None if return_normalized else False
        return normalized if return_normalized else True

    canonical = _canonical_reference_key(normalized)
    item = category.items.filter(is_active=True).filter(
        Q(code__iexact=normalized) |
        Q(label__iexact=normalized) |
        Q(code__iexact=canonical)
    ).order_by("sort_order", "label").first()

    if not item:
        return None if return_normalized else False

    if return_normalized:
        if return_field == "label":
            return item.label
        return item.code
    return True


@transaction.atomic
def seed_default_reference_data():
    for category_definition in DEFAULT_REFERENCE_DATA:
        category, _ = ReferenceCategory.objects.update_or_create(
            code=category_definition["code"],
            defaults={
                "name": category_definition["name"],
                "description": category_definition.get("description"),
                "is_active": True,
                "sort_order": category_definition.get("sort_order", 0),
            },
        )

        for index, item_definition in enumerate(category_definition["items"], start=1):
            code, label = item_definition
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

    return get_reference_data()


# TODO: add platform-admin CRUD helpers here when SAFS reference-data management is enabled.
