"""
Plan Models
Manages subscription plans and pricing
"""
from django.db import models


class Plan(models.Model):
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
    
    # Limits
    max_units_allowed = models.IntegerField(
        default=0,
        help_text="Maximum number of units allowed for this plan"
    )
    max_users_allowed = models.IntegerField(
        default=0,
        help_text="Maximum number of users allowed for this plan"
    )
    feature_tier = models.CharField(max_length=50, default='basic')
    entitlements = models.JSONField(default=dict, blank=True)
    
    # Modules - Many-to-Many relationship
    modules = models.ManyToManyField(
        'Modules',
        through='PlanModule',
        related_name='plans',
        help_text="Modules included in this plan"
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
        db_table = 'plans'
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


class PlanModule(models.Model):
    """
    Many-to-Many relationship between Plans and Modules
    Allows a plan to have multiple modules
    """
    
    plan = models.ForeignKey(
        'Plan',
        on_delete=models.CASCADE,
        related_name='plan_modules'
    )
    module = models.ForeignKey(
        'Modules',
        on_delete=models.CASCADE,
        related_name='module_plans'
    )
    
    # Optional: Add configuration per plan-module relationship
    is_enabled_by_default = models.BooleanField(
        default=True,
        help_text="Whether this module is enabled by default for this plan"
    )
    
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        db_table = 'plan_modules'
        unique_together = [['plan', 'module']]
        verbose_name = 'Plan Module'
        verbose_name_plural = 'Plan Modules'
    
    def __str__(self):
        return f"{self.plan.plan} - {self.module.module_name}"
