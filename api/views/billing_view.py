"""
Billing Management Views
Handles billing and payments
"""
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated

from ..models import Billing, OrganizationUsers
from ..serializers import BillingSerializer


class BillingViewSet(viewsets.ModelViewSet):
    queryset = Billing.objects.all()
    serializer_class = BillingSerializer
    permission_classes = [IsAuthenticated]
    
    def get_queryset(self):
        user_orgs = OrganizationUsers.objects.filter(
            user=self.request.user
        ).values_list('organization_id', flat=True)
        return Billing.objects.filter(organization_id__in=user_orgs)
    
    @action(detail=True, methods=['post'])
    def process_payment(self, request, pk=None):
        """Process payment for billing"""
        billing = self.get_object()
        payment_method = request.data.get('payment_method')
        
        # Here you would integrate with payment gateway
        # For now, just update status
        billing.payment_status = 'paid'
        billing.payment_method = payment_method
        billing.save()
        
        return Response({'message': 'Payment processed successfully'})