from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated

from ..models import (
    OrganizationAudience,
    AudienceMember,
    OrganizationUsers,
    Users
)

from ..serializers import (
    OrganizationAudienceSerializer,
    AudienceMemberSerializer
)


class OrganizationAudienceViewSet(viewsets.ModelViewSet):
    serializer_class = OrganizationAudienceSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        """
        Only return audiences belonging to organizations user belongs to
        """
        return OrganizationAudience.objects.filter(
            organization__organizationusers__user=self.request.user,
            is_active=True
        ).distinct()

    def perform_create(self, serializer):
        """
        Automatically assign organization based on user's organization
        """
        org = OrganizationUsers.objects.filter(
            user=self.request.user,
            is_active=True
        ).first()

        if not org:
            raise PermissionError("User does not belong to any organization")

        serializer.save(organization=org.organization)

    # --------------------------------
    # MEMBERS
    # --------------------------------

    @action(detail=True, methods=['get'])
    def members(self, request, pk=None):
        audience = self.get_object()
        members = AudienceMember.objects.filter(
            audience=audience,
            is_active=True
        )
        serializer = AudienceMemberSerializer(members, many=True)
        return Response(serializer.data)

    @action(detail=True, methods=['post'])
    def add_member(self, request, pk=None):
        audience = self.get_object()
        user_id = request.data.get('user_id')

        try:
            user = Users.objects.get(user_id=user_id)
        except Users.DoesNotExist:
            return Response({'error': 'User not found'}, status=404)

        member, created = AudienceMember.objects.get_or_create(
            audience=audience,
            user=user,
            defaults={'is_active': True}
        )

        if not created:
            return Response(
                {'error': 'User already in audience'},
                status=status.HTTP_400_BAD_REQUEST
            )

        return Response({'message': 'User added to audience'})

    @action(detail=True, methods=['post'])
    def remove_member(self, request, pk=None):
        audience = self.get_object()
        user_id = request.data.get('user_id')

        updated = AudienceMember.objects.filter(
            audience=audience,
            user_id=user_id
        ).update(is_active=False)

        if updated == 0:
            return Response({'error': 'Member not found'}, status=404)

        return Response({'message': 'Member removed'})
