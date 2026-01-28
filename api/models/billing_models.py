"""
Billing Models
Payment and billing management with statistics tracking
"""
from django.db import models


class Billing(models.Model):
    """Stores billing and payment records for organizations."""
    
    BILLING_CYCLE_CHOICES = [
        ('monthly', 'Monthly'),
        ('yearly', 'Yearly'),
    ]

    billing_id = models.BigAutoField(primary_key=True)
    organization = models.ForeignKey('Organizations', on_delete=models.CASCADE)
    
    # Plan as Foreign Key to Subscription model
    plan = models.ForeignKey(
        'Subscription',
        on_delete=models.PROTECT,  # Prevent deletion if billings exist
        related_name='billings',
        help_text="Subscription plan for this billing"
    )
    
    amount = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    payment_status = models.CharField(max_length=50, blank=True, null=True)
    payment_method = models.CharField(max_length=50, blank=True, null=True)
    
    # Date fields
    billing_date_dt = models.CharField(max_length=255, blank=True, null=True)
    last_payment_date = models.CharField(max_length=255, blank=True, null=True)
    next_billing_date = models.DateField(blank=True, null=True)
    
    # Billing cycle
    billing_cycle = models.CharField(
        max_length=20,
        choices=BILLING_CYCLE_CHOICES,
        default='monthly'
    )

    class Meta:
        db_table = 'billing'
        indexes = [
            models.Index(fields=['payment_status']),
            models.Index(fields=['organization', '-billing_date_dt']),
        ]
    
    def __str__(self):
        return f"{self.organization.name} - {self.plan.plan} ({self.payment_status})"


class OrganizationBillingStatistics(models.Model):
    """
    Global statistics table for dashboard metrics
    Single record that aggregates all billing data
    Auto-updated via signals when billing records change
    """
    
    stat_id = models.BigAutoField(primary_key=True)
    
    # Dashboard metrics - Global totals
    organizations_count = models.IntegerField(
        default=0,
        help_text="Total number of organizations with billing records"
    )
    active_subscriptions = models.IntegerField(
        default=0,
        help_text="Count of organizations with 'paid' status"
    )
    overdue_billings = models.IntegerField(
        default=0,
        help_text="Count of organizations with 'overdue' status"
    )
    
    # Financial metrics (pre-calculated for speed)
    total_billed = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        default=0,
        help_text="Global total of all paid invoices"
    )
    total_pending = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        default=0,
        help_text="Global total of pending payments"
    )
    total_overdue = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        default=0,
        help_text="Global total of overdue payments"
    )
    
    # Invoice counters
    total_invoices = models.IntegerField(
        default=0,
        help_text="Total number of all invoices"
    )
    paid_invoices = models.IntegerField(
        default=0,
        help_text="Total number of paid invoices"
    )
    pending_invoices = models.IntegerField(
        default=0,
        help_text="Total number of pending invoices"
    )
    overdue_invoices = models.IntegerField(
        default=0,
        help_text="Total number of overdue invoices"
    )
    
    # Financial health indicators
    average_invoice_amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0,
        help_text="Average amount across all invoices"
    )
    
    # Metadata
    last_updated = models.DateTimeField(auto_now=True)
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        db_table = 'organization_billing_statistics'
        verbose_name = 'Organization Billing Statistics'
        verbose_name_plural = 'Organization Billing Statistics'
        indexes = [
            models.Index(fields=['-last_updated']),
        ]
    
    def __str__(self):
        return f"Global Billing Statistics (Updated: {self.last_updated})"


class BillingHistory(models.Model):
    """
    Historical snapshots for trend analysis and reporting
    Generated periodically (daily/weekly/monthly)
    """
    
    history_id = models.BigAutoField(primary_key=True)
    organization = models.ForeignKey('Organizations', on_delete=models.CASCADE)
    
    # Snapshot data
    total_paid = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    active_subscriptions = models.IntegerField(default=0)
    overdue_count = models.IntegerField(default=0)
    pending_count = models.IntegerField(default=0)
    
    # Time period
    snapshot_date = models.DateField()
    snapshot_type = models.CharField(
        max_length=20,
        choices=[
            ('daily', 'Daily'),
            ('weekly', 'Weekly'),
            ('monthly', 'Monthly'),
        ],
        default='daily'
    )
    
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        db_table = 'billing_history'
        unique_together = [['organization', 'snapshot_date', 'snapshot_type']]
        indexes = [
            models.Index(fields=['snapshot_date', 'snapshot_type']),
            models.Index(fields=['organization', '-snapshot_date']),
        ]
    
    def __str__(self):
        return f"{self.organization.name} - {self.snapshot_date} ({self.snapshot_type})"