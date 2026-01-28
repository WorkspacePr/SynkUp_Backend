from django.apps import AppConfig


class ApiConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'api'

    def ready(self):
        """
        Import signals when Django starts
        This ensures signals are registered and active
        """
        import api.signals.billing_signals