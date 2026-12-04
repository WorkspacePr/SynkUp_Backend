"""
Billing Models
Payment and billing management with statistics tracking
"""
from django.db import models
import uuid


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
        'Plan',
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


class OrganizationPaymentMethod(models.Model):
    organization = models.OneToOneField(
        'Organizations', on_delete=models.CASCADE, related_name='payment_method'
    )
    provider = models.CharField(max_length=50, default='mock')
    provider_customer_ref = models.CharField(max_length=255, blank=True)
    provider_payment_method_ref = models.CharField(max_length=255)
    brand = models.CharField(max_length=50, blank=True)
    last4 = models.CharField(max_length=4, blank=True)
    expiry_month = models.PositiveSmallIntegerField(null=True, blank=True)
    expiry_year = models.PositiveSmallIntegerField(null=True, blank=True)
    is_default = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'organization_payment_methods'


class Invoice(models.Model):
    STATUS_CHOICES = [('draft', 'Draft'), ('open', 'Open'), ('paid', 'Paid'), ('void', 'Void'), ('uncollectible', 'Uncollectible')]
    invoice_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey('Organizations', on_delete=models.CASCADE, related_name='invoices')
    subscription = models.ForeignKey('OrganizationSubscription', on_delete=models.SET_NULL, null=True, blank=True, related_name='invoices')
    provider = models.CharField(max_length=50, default='mock')
    provider_invoice_ref = models.CharField(max_length=255, unique=True)
    number = models.CharField(max_length=100, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='open')
    currency = models.CharField(max_length=3, default='NGN')
    amount_due = models.DecimalField(max_digits=12, decimal_places=2)
    amount_paid = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    period_start = models.DateTimeField(null=True, blank=True)
    period_end = models.DateTimeField(null=True, blank=True)
    issued_at = models.DateTimeField()
    paid_at = models.DateTimeField(null=True, blank=True)
    provider_download_url = models.URLField(max_length=1000, blank=True)
    provider_receipt_url = models.URLField(max_length=1000, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'subscription_invoices'
        ordering = ['-issued_at', '-created_at']
        indexes = [models.Index(fields=['organization', '-issued_at'])]


class BillingWebhookEvent(models.Model):
    provider = models.CharField(max_length=50)
    provider_event_id = models.CharField(max_length=255)
    event_type = models.CharField(max_length=100)
    payload = models.JSONField(default=dict)
    processed_at = models.DateTimeField(null=True, blank=True)
    processing_error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'billing_webhook_events'
        constraints = [models.UniqueConstraint(fields=['provider', 'provider_event_id'], name='uniq_billing_provider_event')]


class PaystackCheckout(models.Model):
    reference = models.CharField(max_length=100, primary_key=True)
    organization = models.ForeignKey('Organizations', on_delete=models.CASCADE)
    actor = models.ForeignKey('Users', on_delete=models.PROTECT)
    plan = models.ForeignKey('Plan', on_delete=models.PROTECT)
    billing_cycle = models.CharField(max_length=20)
    payer_email = models.EmailField()
    amount_kobo = models.PositiveBigIntegerField()
    currency = models.CharField(max_length=3, default='NGN')
    provider_plan_code = models.CharField(max_length=100)
    status = models.CharField(max_length=20, default='pending')
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)
    verified_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'paystack_checkouts'
        indexes = [models.Index(fields=['organization', 'status'])]


class PaymentMethodSetupAttempt(models.Model):
    setup_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey('Organizations', on_delete=models.CASCADE)
    subscription = models.ForeignKey('OrganizationSubscription', on_delete=models.CASCADE)
    actor = models.ForeignKey('Users', on_delete=models.PROTECT)
    provider_subscription_code = models.CharField(max_length=100)
    provider_customer_code = models.CharField(max_length=100)
    previous_authorization_ref = models.CharField(max_length=255)
    return_url = models.URLField(max_length=1000)
    status = models.CharField(max_length=20, default='pending')
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'payment_method_setup_attempts'
        indexes = [models.Index(fields=['organization', 'status'])]
