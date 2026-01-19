"""
Billing Management Views
Handles billing and payments with advanced features
"""
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from rest_framework.pagination import PageNumberPagination
from rest_framework import filters
from django_filters.rest_framework import DjangoFilterBackend
from django.db.models import Sum, Q, Count

from ..models import Billing, OrganizationUsers, Organizations
from ..serializers import BillingSerializer, BillingListSerializer


class BillingPagination(PageNumberPagination):
    """Custom pagination for billing records"""
    page_size = 10
    page_size_query_param = 'page_size'
    max_page_size = 100


class BillingViewSet(viewsets.ModelViewSet):
    """
    ViewSet for managing billing records
    
    Provides:
    - List/Create/Update/Delete billing records
    - Dashboard statistics
    - Search by organization name
    - Filter by payment status
    - Pagination
    """
    
    queryset = Billing.objects.all()
    serializer_class = BillingSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = BillingPagination
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    
    # Filter by payment_status
    filterset_fields = ['payment_status', 'plan_name']
    
    # Search by organization name
    search_fields = ['organization__name', 'plan_name']
    
    # Ordering options
    ordering_fields = ['billing_date_dt', 'amount', 'payment_status']
    ordering = ['-billing_date_dt']  # Default: newest first
    
    def get_queryset(self):
        """Filter billing records by user's organizations"""
        user_orgs = OrganizationUsers.objects.filter(
            user=self.request.user
        ).values_list('organization_id', flat=True)
        
        # Base queryset
        queryset = Billing.objects.filter(
            organization_id__in=user_orgs
        ).select_related('organization')  # Optimize query
        
        # Custom filter for payment status (supports 'all')
        status_filter = self.request.query_params.get('status', None)
        if status_filter and status_filter != 'all':
            queryset = queryset.filter(payment_status=status_filter)
        
        return queryset
    
    def get_serializer_class(self):
        """Use different serializers for list vs detail"""
        if self.action == 'list':
            return BillingListSerializer
        return BillingSerializer
    
    @action(detail=False, methods=['get'])
    def dashboard_stats(self, request):
        """
        Get dashboard statistics for billing overview
        
        Returns:
        - organizations_registered: Total organizations count
        - active_subscriptions: Count of 'paid' billings
        - overdue_billings: Count of 'overdue' billings
        - total_billed: Sum of amounts with 'paid' status
        """
        
        # Get user's organizations
        user_orgs = OrganizationUsers.objects.filter(
            user=request.user
        ).values_list('organization_id', flat=True)
        
        # 1. Total Organizations Registered
        organizations_registered = Organizations.objects.filter(
            organization_id__in=user_orgs
        ).count()
        
        # 2. Active Subscriptions (paid status)
        active_subscriptions = Billing.objects.filter(
            organization_id__in=user_orgs,
            payment_status='paid'
        ).count()
        
        # 3. Overdue Billings
        overdue_billings = Billing.objects.filter(
            organization_id__in=user_orgs,
            payment_status='overdue'
        ).count()
        
        # 4. Total Billed Amount (sum of paid amounts)
        total_billed_data = Billing.objects.filter(
            organization_id__in=user_orgs,
            payment_status='paid'
        ).aggregate(total=Sum('amount'))
        
        total_billed = total_billed_data['total'] or 0
        
        # Format total_billed with commas
        total_billed_formatted = f"{total_billed:,.2f}"
        
        return Response({
            'organizations_registered': organizations_registered,
            'active_subscriptions': active_subscriptions,
            'overdue_billings': overdue_billings,
            'total_billed': float(total_billed),
            'total_billed_formatted': total_billed_formatted,
            'currency': 'NGN'  # You can make this configurable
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
        ).select_related('organization')
        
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
        ).select_related('organization')
        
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
        
        Body params:
        - payment_method: Payment method used (e.g., 'card', 'transfer')
        """
        billing = self.get_object()
        payment_method = request.data.get('payment_method')
        
        if not payment_method:
            return Response({
                'error': 'Payment method is required'
            }, status=status.HTTP_400_BAD_REQUEST)
        
        # Here you would integrate with payment gateway
        # For now, just update status
        billing.payment_status = 'paid'
        billing.payment_method = payment_method
        
        # Update billing date to current time
        from django.utils import timezone
        billing.billing_date_dt = timezone.now().isoformat()
        billing.save()
        
        return Response({
            'message': 'Payment processed successfully',
            'billing': BillingSerializer(billing).data
        })
    
    @action(detail=False, methods=['get'])
    def payment_summary(self, request):
        """
        Get payment summary grouped by status
        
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
        Get distribution of billing plans
        
        Returns count of organizations on each plan
        """
        user_orgs = OrganizationUsers.objects.filter(
            user=request.user
        ).values_list('organization_id', flat=True)
        
        distribution = Billing.objects.filter(
            organization_id__in=user_orgs
        ).values('plan_name').annotate(
            count=Count('billing_id'),
            total_revenue=Sum('amount', filter=Q(payment_status='paid'))
        ).order_by('-count')
        
        return Response({
            'distribution': list(distribution)
        })