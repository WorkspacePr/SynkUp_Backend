"""
Subscription Models
Manages subscription plans and pricing
"""
from django.db import models


class Subscription(models.Model):
    """
    Subscription plans with pricing tiers
    Tracks organization count per plan
    """
    
    # Plan name as primary key (e.g., 'starter', 'enterprise', 'professional')
    plan = models.CharField(max_length=100, primary_key=True)
    
    # Pricing
    amount_monthly = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        help_text="Monthly subscription price"
    )
    amount_yearly = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        help_text="Yearly subscription price"
    )
    
    # Organization tracking
    organization_count = models.IntegerField(
        default=0,
        help_text="Number of organizations subscribed to this plan"
    )
    
    # Plan status
    is_active = models.BooleanField(
        default=True,
        help_text="Whether this plan is active/available for subscription"
    )
    
    # Metadata
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        db_table = 'subscriptions'
        verbose_name = 'Subscription Plan'
        verbose_name_plural = 'Subscription Plans'
        ordering = ['plan']
    
    def __str__(self):
        return f"{self.plan.title()} Plan - ₦{self.amount_monthly}/month"
    
    def can_suspend(self):
        """Check if plan can be suspended (no active organizations)"""
        return self.organization_count == 0
    
    def can_delete(self):
        """Check if plan can be deleted (no active organizations)"""
        return self.organization_count == 0