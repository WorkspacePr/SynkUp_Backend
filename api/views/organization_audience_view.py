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


# ============================================================
# ORGANIZATION AUDIENCE VIEWSET
# ============================================================

class OrganizationAudienceViewSet(viewsets.ModelViewSet):
    """
    Manages organization audiences (e.g., Class, Department, Team).

    Responsibilities:
    - List audiences user has access to
    - Create audiences within user's organization
    - Manage audience members
    """

    serializer_class = OrganizationAudienceSerializer
    permission_classes = [IsAuthenticated]


    # --------------------------------------------------------
    # QUERYSET FILTERING
    # --------------------------------------------------------
    def get_queryset(self):
        """
        Return only active audiences belonging to
        organizations the user is a member of.
        """

        return OrganizationAudience.objects.filter(
            organization__organizationusers__user=self.request.user,
            is_active=True
        ).distinct()


    # --------------------------------------------------------
    # CREATE AUDIENCE
    # --------------------------------------------------------
    def perform_create(self, serializer):
        """
        Automatically assign organization based on
        the authenticated user's organization.
        """

        org = OrganizationUsers.objects.filter(
            user=self.request.user,
            is_active=True
        ).first()

        if not org:
            raise PermissionError(
                "User does not belong to any organization"
            )

        serializer.save(organization=org.organization)


    # ========================================================
    # AUDIENCE MEMBERS MANAGEMENT
    # ========================================================

    # --------------------------------------------------------
    # LIST MEMBERS
    # --------------------------------------------------------
    @action(detail=True, methods=['get'])
    def members(self, request, pk=None):
        """
        Returns active members of an audience.
        """

        audience = self.get_object()

        members = AudienceMember.objects.filter(
            audience=audience,
            is_active=True
        )

        serializer = AudienceMemberSerializer(members, many=True)

        return Response(serializer.data)


    # --------------------------------------------------------
    # ADD MEMBER
    # --------------------------------------------------------
    @action(detail=True, methods=['post'])
    def add_member(self, request, pk=None):
        """
        Adds a user to an audience.
        """

        audience = self.get_object()
        user_id = request.data.get('user_id')

        try:
            user = Users.objects.get(user_id=user_id)
        except Users.DoesNotExist:
            return Response(
                {'error': 'User not found'},
                status=status.HTTP_404_NOT_FOUND
            )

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


    # --------------------------------------------------------
    # REMOVE MEMBER (SOFT REMOVE)
    # --------------------------------------------------------
    @action(detail=True, methods=['post'])
    def remove_member(self, request, pk=None):
        """
        Soft removes a member from audience
        by setting is_active = False.
        """

        audience = self.get_object()
        user_id = request.data.get('user_id')

        updated = AudienceMember.objects.filter(
            audience=audience,
            user_id=user_id
        ).update(is_active=False)

        if updated == 0:
            return Response(
                {'error': 'Member not found'},
                status=status.HTTP_404_NOT_FOUND
            )

        return Response({'message': 'Member removed'})
