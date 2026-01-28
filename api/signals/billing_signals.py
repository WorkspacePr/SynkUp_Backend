"""
Billing Signals
Auto-update GLOBAL billing statistics and subscription organization counts
"""
from django.db.models.signals import post_save, post_delete, pre_save
from django.dispatch import receiver
from django.db.models import Sum, Count, Q
from django.utils import timezone
from datetime import datetime
from dateutil.relativedelta import relativedelta

from ..models import Billing, OrganizationBillingStatistics, Organizations, Subscription


@receiver(post_save, sender=Billing)
def update_global_billing_statistics(sender, instance, created, **kwargs):
    """
    Update GLOBAL billing statistics when any billing record is saved
    This maintains a single statistics record for the entire dashboard
    """
    # Get or create the single global statistics record
    stats, _ = OrganizationBillingStatistics.objects.get_or_create(
        stat_id=1  # Always use ID 1 for the global record
    )
    
    # Get ALL billings across all organizations
    all_billings = Billing.objects.all()
    
    # === Dashboard Metrics ===
    
    # 1. Organizations Count - unique orgs with billing records
    stats.organizations_count = all_billings.values('organization').distinct().count()
    
    # 2. Active Subscriptions - count of orgs with 'paid' status
    # Get latest billing per organization with 'paid' status
    paid_orgs = all_billings.filter(
        payment_status='paid'
    ).values('organization').distinct().count()
    stats.active_subscriptions = paid_orgs
    
    # 3. Overdue Billings - count of orgs with 'overdue' status
    overdue_orgs = all_billings.filter(
        payment_status='overdue'
    ).values('organization').distinct().count()
    stats.overdue_billings = overdue_orgs
    
    # === Financial Metrics ===
    
    # 4. Total Billed - sum of all PAID invoices
    stats.total_billed = all_billings.filter(
        payment_status='paid'
    ).aggregate(Sum('amount'))['amount__sum'] or 0
    
    stats.total_pending = all_billings.filter(
        payment_status='pending'
    ).aggregate(Sum('amount'))['amount__sum'] or 0
    
    stats.total_overdue = all_billings.filter(
        payment_status='overdue'
    ).aggregate(Sum('amount'))['amount__sum'] or 0
    
    # === Invoice Counters ===
    stats.total_invoices = all_billings.count()
    stats.paid_invoices = all_billings.filter(payment_status='paid').count()
    stats.overdue_invoices = all_billings.filter(payment_status='overdue').count()
    stats.pending_invoices = all_billings.filter(payment_status='pending').count()
    
    # === Average Invoice Amount ===
    if stats.total_invoices > 0:
        total_amount = all_billings.aggregate(Sum('amount'))['amount__sum'] or 0
        stats.average_invoice_amount = total_amount / stats.total_invoices
    else:
        stats.average_invoice_amount = 0
    
    # Save the updated global statistics
    stats.save()
    
    print(f"✅ Updated GLOBAL billing statistics")
    print(f"   - Organizations: {stats.organizations_count}")
    print(f"   - Active Subscriptions: {stats.active_subscriptions}")
    print(f"   - Overdue Billings: {stats.overdue_billings}")
    print(f"   - Total Billed: {stats.total_billed}")


@receiver(post_delete, sender=Billing)
def update_global_billing_statistics_on_delete(sender, instance, **kwargs):
    """
    Update GLOBAL statistics when billing record is deleted
    Recalculates all global stats
    """
    try:
        # Get the single global statistics record
        stats = OrganizationBillingStatistics.objects.get(stat_id=1)
        
        # Get remaining billings
        all_billings = Billing.objects.all()
        
        # Recalculate everything
        stats.organizations_count = all_billings.values('organization').distinct().count()
        
        stats.active_subscriptions = all_billings.filter(
            payment_status='paid'
        ).values('organization').distinct().count()
        
        stats.overdue_billings = all_billings.filter(
            payment_status='overdue'
        ).values('organization').distinct().count()
        
        stats.total_billed = all_billings.filter(
            payment_status='paid'
        ).aggregate(Sum('amount'))['amount__sum'] or 0
        
        stats.total_pending = all_billings.filter(
            payment_status='pending'
        ).aggregate(Sum('amount'))['amount__sum'] or 0
        
        stats.total_overdue = all_billings.filter(
            payment_status='overdue'
        ).aggregate(Sum('amount'))['amount__sum'] or 0
        
        stats.total_invoices = all_billings.count()
        stats.paid_invoices = all_billings.filter(payment_status='paid').count()
        stats.overdue_invoices = all_billings.filter(payment_status='overdue').count()
        stats.pending_invoices = all_billings.filter(payment_status='pending').count()
        
        # Recalculate average
        if stats.total_invoices > 0:
            total_amount = all_billings.aggregate(Sum('amount'))['amount__sum'] or 0
            stats.average_invoice_amount = total_amount / stats.total_invoices
        else:
            stats.average_invoice_amount = 0
        
        stats.save()
        
        print(f"✅ Updated GLOBAL billing statistics after deletion")
        
    except OrganizationBillingStatistics.DoesNotExist:
        print(f"⚠️ No global statistics record found - creating one")
        # Trigger creation by calling the post_save signal manually
        if Billing.objects.exists():
            first_billing = Billing.objects.first()
            update_global_billing_statistics(Billing, first_billing, False)


# === Subscription Organization Count Signals ===

@receiver(post_save, sender=Billing)
def update_subscription_organization_count(sender, instance, created, **kwargs):
    """
    Update organization_count for the subscription plan
    Counts unique organizations per plan
    """
    plan = instance.plan
    
    # Count unique organizations using this plan
    org_count = Billing.objects.filter(
        plan=plan
    ).values('organization').distinct().count()
    
    # Update the subscription's organization count
    plan.organization_count = org_count
    plan.save(update_fields=['organization_count'])
    
    print(f"✅ Updated organization count for '{plan.plan}' plan: {org_count}")


@receiver(post_delete, sender=Billing)
def update_subscription_organization_count_on_delete(sender, instance, **kwargs):
    """
    Update organization_count when billing is deleted
    """
    plan = instance.plan
    
    # Count remaining unique organizations using this plan
    org_count = Billing.objects.filter(
        plan=plan
    ).values('organization').distinct().count()
    
    # Update the subscription's organization count
    plan.organization_count = org_count
    plan.save(update_fields=['organization_count'])
    
    print(f"✅ Updated organization count for '{plan.plan}' plan after deletion: {org_count}")


@receiver(pre_save, sender=Billing)
def handle_plan_change(sender, instance, **kwargs):
    """
    Handle when a billing record's plan is changed
    Update organization counts for both old and new plans
    """
    if instance.pk:  # Only for existing records (updates)
        try:
            old_billing = Billing.objects.get(pk=instance.pk)
            old_plan = old_billing.plan
            new_plan = instance.plan
            
            # If plan has changed
            if old_plan != new_plan:
                # This will be handled by post_save signal
                # Just marking for clarity
                instance._plan_changed = True
                instance._old_plan = old_plan
        except Billing.DoesNotExist:
            pass


@receiver(post_save, sender=Billing)
def update_both_plans_on_change(sender, instance, created, **kwargs):
    """
    Update organization counts for both plans when plan is changed
    """
    if hasattr(instance, '_plan_changed') and instance._plan_changed:
        old_plan = instance._old_plan
        new_plan = instance.plan
        
        # Update old plan count
        old_org_count = Billing.objects.filter(
            plan=old_plan
        ).values('organization').distinct().count()
        old_plan.organization_count = old_org_count
        old_plan.save(update_fields=['organization_count'])
        
        # Update new plan count (already handled by main signal, but just to be sure)
        new_org_count = Billing.objects.filter(
            plan=new_plan
        ).values('organization').distinct().count()
        new_plan.organization_count = new_org_count
        new_plan.save(update_fields=['organization_count'])
        
        print(f"✅ Updated counts after plan change: '{old_plan.plan}'={old_org_count}, '{new_plan.plan}'={new_org_count}")
        
        # Clean up temp attributes
        del instance._plan_changed
        del instance._old_plan