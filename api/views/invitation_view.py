"""
Invitation Management Views
Handles organization invitations
"""
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from django.db.models import Q

from ..models import Invitations, OrganizationUsers
from ..serializers import InvitationSerializer


class InvitationViewSet(viewsets.ModelViewSet):
    queryset = Invitations.objects.all()
    serializer_class = InvitationSerializer
    permission_classes = [IsAuthenticated]
    
    def get_queryset(self):
        user_orgs = OrganizationUsers.objects.filter(
            user=self.request.user
        ).values_list('organization_id', flat=True)
        return Invitations.objects.filter(
            Q(organization_id__in=user_orgs) | Q(invited_by=self.request.user)
        )
    
    @action(detail=True, methods=['post'])
    def accept(self, request, pk=None):
        """Accept invitation"""
        invitation = self.get_object()
        
        # Check if invitation is for current user's email
        if invitation.invited_email != request.user.email:
            return Response({'error': 'This invitation is not for you'}, 
                          status=status.HTTP_403_FORBIDDEN)
        
        if invitation.status != 'pending':
            return Response({'error': 'Invitation already processed'}, 
                          status=status.HTTP_400_BAD_REQUEST)
        
        # Add user to organization
        OrganizationUsers.objects.create(
            organization=invitation.organization,
            user=request.user,
            role_in_org='member'
        )
        
        invitation.status = 'accepted'
        invitation.save()
        
        return Response({'message': 'Invitation accepted successfully'})
    
    @action(detail=True, methods=['post'])
    def decline(self, request, pk=None):
        """Decline invitation"""
        invitation = self.get_object()
        
        if invitation.invited_email != request.user.email:
            return Response({'error': 'This invitation is not for you'}, 
                          status=status.HTTP_403_FORBIDDEN)
        
        invitation.status = 'declined'
        invitation.save()
        
        return Response({'message': 'Invitation declined'})