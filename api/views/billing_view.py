"""
Billing Management Views
Handles billing and payments with advanced features
Optimized with global statistics for dashboard performance
"""
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from rest_framework.pagination import PageNumberPagination
from rest_framework import filters
from django_filters.rest_framework import DjangoFilterBackend
from django.db.models import Sum, Q, Count
from django.core.cache import cache
from django.utils import timezone

from ..models import (
    Billing, 
    OrganizationUsers, 
    Organizations,
    OrganizationBillingStatistics,
    Subscription
)
from ..serializers import BillingSerializer, BillingListSerializer, BillingCreateSerializer


class BillingPagination(PageNumberPagination):
    """Custom pagination for billing records"""
    page_size = 10
    page_size_query_param = 'page_size'
    max_page_size = 100


class BillingViewSet(viewsets.ModelViewSet):
    """
    ViewSet for managing billing records
    Optimized for large-scale with global statistics
    
    Provides:
    - List/Create/Update/Delete billing records
    - Ultra-fast dashboard statistics (from global stats table)
    - Search by organization name
    - Filter by payment status and plan
    - Pagination
    """
    
    queryset = Billing.objects.all()
    serializer_class = BillingSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = BillingPagination
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    
    # Filter by payment_status, plan, billing_cycle
    filterset_fields = ['payment_status', 'plan', 'billing_cycle']
    
    # Search by organization name or plan name
    search_fields = ['organization__name', 'plan__plan']
    
    # Ordering options
    ordering_fields = ['billing_date_dt', 'amount', 'payment_status', 'next_billing_date']
    ordering = ['-billing_date_dt']  # Default: newest first
    
    def get_queryset(self):
        """Filter billing records by user's organizations"""
        user_orgs = OrganizationUsers.objects.filter(
            user=self.request.user
        ).values_list('organization_id', flat=True)
        
        # Base queryset
        queryset = Billing.objects.filter(
            organization_id__in=user_orgs
        ).select_related('organization', 'plan')  # Optimize query
        
        # Custom filter for payment status (supports 'all')
        status_filter = self.request.query_params.get('status', None)
        if status_filter and status_filter != 'all':
            queryset = queryset.filter(payment_status=status_filter)
        
        return queryset
    
    def get_serializer_class(self):
        """Use different serializers for different actions"""
        if self.action == 'list':
            return BillingListSerializer
        elif self.action == 'create':
            return BillingCreateSerializer
        return BillingSerializer
    
    @action(detail=False, methods=['get'])
    def dashboard_stats(self, request):
        """
        ULTRA-OPTIMIZED: Get dashboard statistics from GLOBAL stats table
        
        Returns:
        - organizations_registered: Total organizations with billing records
        - active_subscriptions: Count of organizations with 'paid' status
        - overdue_billings: Count of organizations with 'overdue' status
        - total_billed: Sum of all paid invoices globally
        
        Performance: ~5-50ms even with millions of records (single DB read!)
        """
        
        # Cache key per user
        cache_key = f'billing_dashboard_stats_{request.user.id}'
        cached_stats = cache.get(cache_key)
        
        if cached_stats:
            return Response(cached_stats)
        
        # Single query to the global statistics table
        try:
            stats = OrganizationBillingStatistics.objects.get(stat_id=1)
            
            # Format total_billed with commas
            total_billed_formatted = f"{stats.total_billed:,.2f}"
            
            result = {
                'organizations_registered': stats.organizations_count,
                'active_subscriptions': stats.active_subscriptions,
                'overdue_billings': stats.overdue_billings,
                'total_billed': float(stats.total_billed),
                'total_billed_formatted': total_billed_formatted,
                'currency': 'NGN',
                # Additional metrics
                'total_pending': float(stats.total_pending),
                'total_overdue': float(stats.total_overdue),
                'total_invoices': stats.total_invoices,
                'paid_invoices': stats.paid_invoices,
                'pending_invoices': stats.pending_invoices,
                'overdue_invoices': stats.overdue_invoices,
                'average_invoice_amount': float(stats.average_invoice_amount),
                'last_updated': stats.last_updated.isoformat()
            }
            
            # Cache for 2 minutes
            cache.set(cache_key, result, timeout=120)
            
            return Response(result)
            
        except OrganizationBillingStatistics.DoesNotExist:
            # If no stats exist yet, return zeros
            return Response({
                'organizations_registered': 0,
                'active_subscriptions': 0,
                'overdue_billings': 0,
                'total_billed': 0,
                'total_billed_formatted': '0.00',
                'currency': 'NGN',
                'total_pending': 0,
                'total_overdue': 0,
                'total_invoices': 0,
                'paid_invoices': 0,
                'pending_invoices': 0,
                'overdue_invoices': 0,
                'average_invoice_amount': 0,
            })
    
    @action(detail=False, methods=['get'])
    def filter_by_status(self, request):
        """
        Filter billing records by payment status
        
        Query params:
        - status: 'all', 'paid', 'pending', 'overdue'
        """
        status_param = request.query_params.get('status', 'all')
        
        user_orgs = OrganizationUsers.objects.filter(
            user=request.user
        ).values_list('organization_id', flat=True)
        
        queryset = Billing.objects.filter(
            organization_id__in=user_orgs
        ).select_related('organization', 'plan')
        
        if status_param != 'all':
            queryset = queryset.filter(payment_status=status_param)
        
        # Apply pagination
        page = self.paginate_queryset(queryset)
        if page is not None:
            serializer = BillingListSerializer(page, many=True)
            return self.get_paginated_response(serializer.data)
        
        serializer = BillingListSerializer(queryset, many=True)
        return Response(serializer.data)
    
    @action(detail=False, methods=['get'])
    def filter_by_plan(self, request):
        """
        NEW: Filter billing records by subscription plan
        
        Query params:
        - plan: plan name (e.g., 'starter', 'enterprise')
        """
        plan_param = request.query_params.get('plan', None)
        
        if not plan_param:
            return Response({
                'error': 'Plan parameter is required'
            }, status=status.HTTP_400_BAD_REQUEST)
        
        user_orgs = OrganizationUsers.objects.filter(
            user=request.user
        ).values_list('organization_id', flat=True)
        
        queryset = Billing.objects.filter(
            organization_id__in=user_orgs,
            plan__plan=plan_param
        ).select_related('organization', 'plan')
        
        # Apply pagination
        page = self.paginate_queryset(queryset)
        if page is not None:
            serializer = BillingListSerializer(page, many=True)
            return self.get_paginated_response(serializer.data)
        
        serializer = BillingListSerializer(queryset, many=True)
        return Response(serializer.data)
    
    @action(detail=False, methods=['get'])
    def search_organization(self, request):
        """
        Search billing records by organization name
        
        Query params:
        - q: search query
        """
        search_query = request.query_params.get('q', '')
        
        if not search_query:
            return Response({
                'error': 'Search query is required'
            }, status=status.HTTP_400_BAD_REQUEST)
        
        user_orgs = OrganizationUsers.objects.filter(
            user=request.user
        ).values_list('organization_id', flat=True)
        
        queryset = Billing.objects.filter(
            organization_id__in=user_orgs,
            organization__name__icontains=search_query
        ).select_related('organization', 'plan')
        
        # Apply pagination
        page = self.paginate_queryset(queryset)
        if page is not None:
            serializer = BillingListSerializer(page, many=True)
            return self.get_paginated_response(serializer.data)
        
        serializer = BillingListSerializer(queryset, many=True)
        return Response(serializer.data)
    
    @action(detail=True, methods=['post'])
    def process_payment(self, request, pk=None):
        """
        Process payment for a billing record
        Global statistics will be auto-updated via signals
        
        Body params:
        - payment_method: Payment method used (e.g., 'card', 'transfer')
        """
        billing = self.get_object()
        payment_method = request.data.get('payment_method')
        
        if not payment_method:
            return Response({
                'error': 'Payment method is required'
            }, status=status.HTTP_400_BAD_REQUEST)
        
        # Update billing record
        billing.payment_status = 'paid'
        billing.payment_method = payment_method
        
        # Update payment dates
        now = timezone.now()
        billing.billing_date_dt = now.isoformat()
        billing.last_payment_date = now.isoformat()
        
        # Calculate next billing date based on cycle
        from dateutil.relativedelta import relativedelta
        if billing.billing_cycle == 'monthly':
            next_date = now + relativedelta(months=1)
        elif billing.billing_cycle == 'yearly':
            next_date = now + relativedelta(years=1)
        else:
            next_date = now + relativedelta(months=1)  # Default
        
        billing.next_billing_date = next_date.date()
        billing.save()  # Signals will auto-update global statistics!
        
        # Invalidate cache
        cache_key = f'billing_dashboard_stats_{request.user.id}'
        cache.delete(cache_key)
        
        return Response({
            'message': 'Payment processed successfully',
            'billing': BillingSerializer(billing).data
        })
    
    @action(detail=False, methods=['get'])
    def payment_summary(self, request):
        """
        Get payment summary by status
        
        Returns count and total amount for each payment status
        """
        user_orgs = OrganizationUsers.objects.filter(
            user=request.user
        ).values_list('organization_id', flat=True)
        
        summary = Billing.objects.filter(
            organization_id__in=user_orgs
        ).values('payment_status').annotate(
            count=Count('billing_id'),
            total_amount=Sum('amount')
        ).order_by('payment_status')
        
        return Response({
            'summary': list(summary)
        })
    
    @action(detail=False, methods=['get'])
    def plan_distribution(self, request):
        """
        Get distribution of billing by subscription plans
        
        Returns count of organizations on each plan with revenue
        """
        user_orgs = OrganizationUsers.objects.filter(
            user=request.user
        ).values_list('organization_id', flat=True)
        
        distribution = Billing.objects.filter(
            organization_id__in=user_orgs
        ).values('plan__plan').annotate(
            count=Count('organization', distinct=True),
            total_revenue=Sum('amount', filter=Q(payment_status='paid'))
        ).order_by('-count')
        
        return Response({
            'distribution': list(distribution)
        })
    
    @action(detail=False, methods=['get'])
    def billing_cycle_distribution(self, request):
        """
        Get distribution by billing cycle (monthly vs yearly)
        """
        user_orgs = OrganizationUsers.objects.filter(
            user=request.user
        ).values_list('organization_id', flat=True)
        
        distribution = Billing.objects.filter(
            organization_id__in=user_orgs
        ).values('billing_cycle').annotate(
            count=Count('billing_id'),
            total_revenue=Sum('amount', filter=Q(payment_status='paid'))
        ).order_by('billing_cycle')
        
        return Response({
            'distribution': list(distribution)
        })
    
    @action(detail=False, methods=['get'])
    def upcoming_renewals(self, request):
        """
        Get billings with upcoming renewal dates
        
        Query params:
        - days: Number of days ahead to look (default: 30)
        """
        from datetime import timedelta
        
        days_ahead = int(request.query_params.get('days', 30))
        today = timezone.now().date()
        future_date = today + timedelta(days=days_ahead)
        
        user_orgs = OrganizationUsers.objects.filter(
            user=request.user
        ).values_list('organization_id', flat=True)
        
        upcoming = Billing.objects.filter(
            organization_id__in=user_orgs,
            next_billing_date__gte=today,
            next_billing_date__lte=future_date,
            payment_status='paid'  # Only active subscriptions
        ).select_related('organization', 'plan').order_by('next_billing_date')
        
        # Apply pagination
        page = self.paginate_queryset(upcoming)
        if page is not None:
            serializer = BillingListSerializer(page, many=True)
            return self.get_paginated_response(serializer.data)
        
        serializer = BillingListSerializer(upcoming, many=True)
        return Response(serializer.data)
    
    @action(detail=False, methods=['get'])
    def organization_billing_details(self, request):
        """
        Get detailed billing info for a specific organization
        
        Query params:
        - organization_id: ID of the organization
        """
        org_id = request.query_params.get('organization_id')
        
        if not org_id:
            return Response({
                'error': 'organization_id is required'
            }, status=status.HTTP_400_BAD_REQUEST)
        
        # Verify user has access to this organization
        user_orgs = OrganizationUsers.objects.filter(
            user=request.user
        ).values_list('organization_id', flat=True)
        
        if int(org_id) not in user_orgs:
            return Response({
                'error': 'Access denied to this organization'
            }, status=status.HTTP_403_FORBIDDEN)
        
        # Get all billings for this organization
        org_billings = Billing.objects.filter(
            organization_id=org_id
        ).select_related('plan').order_by('-billing_date_dt')
        
        # Calculate statistics for this specific organization
        total_paid = org_billings.filter(
            payment_status='paid'
        ).aggregate(Sum('amount'))['amount__sum'] or 0
        
        total_pending = org_billings.filter(
            payment_status='pending'
        ).aggregate(Sum('amount'))['amount__sum'] or 0
        
        total_overdue = org_billings.filter(
            payment_status='overdue'
        ).aggregate(Sum('amount'))['amount__sum'] or 0
        
        # Get latest billing
        latest_billing = org_billings.first()
        
        organization = Organizations.objects.get(organization_id=org_id)
        
        return Response({
            'organization_id': org_id,
            'organization_name': organization.name,
            'current_plan': latest_billing.plan.plan if latest_billing else None,
            'billing_cycle': latest_billing.billing_cycle if latest_billing else None,
            'payment_status': latest_billing.payment_status if latest_billing else None,
            'total_paid': float(total_paid),
            'total_pending': float(total_pending),
            'total_overdue': float(total_overdue),
            'total_invoices': org_billings.count(),
            'paid_invoices': org_billings.filter(payment_status='paid').count(),
            'overdue_invoices': org_billings.filter(payment_status='overdue').count(),
            'pending_invoices': org_billings.filter(payment_status='pending').count(),
            'last_payment_date': latest_billing.last_payment_date if latest_billing else None,
            'next_billing_date': latest_billing.next_billing_date if latest_billing else None,
        })