import importlib

from django.apps import apps
from django.test import TestCase

from api.models import OrganizationAudience, Organizations, Unit
from api.services.reference_data_service import seed_default_reference_data


class CanonicalAudienceTypeMigrationTests(TestCase):
    def setUp(self):
        seed_default_reference_data()
        self.organization = Organizations.objects.create(
            name="Migration Audience Org",
            slug="migration-audience-org",
            subdomain="migration-audience-org",
            organization_type="School",
        )
        self.unit = Unit.objects.create(organization=self.organization, name="Migration Unit")

    def test_legacy_service_is_migrated_and_record_remains_readable(self):
        audience = OrganizationAudience.objects.create(
            organization=self.organization,
            unit=self.unit,
            name="Legacy Service Audience",
            audience_type="service_group",
        )
        OrganizationAudience.objects.filter(pk=audience.pk).update(audience_type="service")

        migration = importlib.import_module("api.migrations.0031_canonical_audience_types")
        migration.forwards(apps, None)

        audience.refresh_from_db()
        self.assertEqual(audience.audience_type, "service_group")
        self.assertEqual(audience.get_audience_type_display(), "Service Group")
