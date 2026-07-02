from django.core.management.base import BaseCommand

from api.services.reference_data_service import seed_default_reference_data


class Command(BaseCommand):
    help = "Seed default reference data for onboarding and platform dropdowns."

    def handle(self, *args, **options):
        seed_default_reference_data()
        self.stdout.write(self.style.SUCCESS("Reference data seeded successfully."))
