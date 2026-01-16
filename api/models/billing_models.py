"""
Billing Models
Payment and billing management
"""
from django.db import models


class Billing(models.Model):
    """Stores billing and payment records for organizations."""

    billing_id = models.BigAutoField(primary_key=True)
    organization = models.ForeignKey('Organizations', on_delete=models.CASCADE)  # Related organization
    plan_name = models.CharField(max_length=100, blank=True, null=True)  # Subscription or plan name
    amount = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)  # Payment amount
    payment_status = models.CharField(max_length=50, blank=True, null=True)  # e.g., paid, pending
    payment_method = models.CharField(max_length=50, blank=True, null=True)  # e.g., card, transfer
    billing_date = models.CharField(max_length=50, blank=True, null=True)  # Raw billing date
    billing_date_dt = models.CharField(max_length=255, blank=True, null=True)  # Parsed datetime string

    class Meta:
        db_table = 'billing'
