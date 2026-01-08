"""
Support Ticket Management Views
Handles customer support tickets
"""
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated

from ..models import SupportTickets
from ..serializers import SupportTicketSerializer


class SupportTicketViewSet(viewsets.ModelViewSet):
    queryset = SupportTickets.objects.all()
    serializer_class = SupportTicketSerializer
    permission_classes = [IsAuthenticated]
    
    def get_queryset(self):
        if self.request.user.is_superuser:
            return SupportTickets.objects.all()
        return SupportTickets.objects.filter(user=self.request.user)
    
    def perform_create(self, serializer):
        serializer.save(user=self.request.user)
    
    @action(detail=True, methods=['post'])
    def resolve(self, request, pk=None):
        """Resolve support ticket"""
        ticket = self.get_object()
        ticket.status = 'resolved'
        ticket.resolved_by = request.user
        ticket.save()
        return Response({'message': 'Ticket resolved successfully'})