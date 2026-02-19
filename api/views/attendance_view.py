from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated

from ..models import (
    AttendanceSession,
    OrganizationUsers,
    OrganizationModules,
)

from ..serializers import AttendanceSessionSerializer


# ============================================================
# ATTENDANCE SESSION VIEWSET
# ============================================================

class AttendanceSessionViewSet(viewsets.ModelViewSet):
    """
    Manages attendance sessions.

    Responsibilities:
    - List sessions for user's organization
    - Create new sessions (with validation)
    - Activate session
    - Close session
    """

    serializer_class = AttendanceSessionSerializer
    permission_classes = [IsAuthenticated]


    # --------------------------------------------------------
    # QUERYSET FILTERING
    # --------------------------------------------------------
    def get_queryset(self):
        """
        Restrict sessions to organizations
        where the current user is a member.
        """

        return AttendanceSession.objects.filter(
            organization__organizationusers__user=self.request.user
        ).distinct()


    # --------------------------------------------------------
    # CREATE SESSION
    # --------------------------------------------------------
    def perform_create(self, serializer):
        """
        Creates a new attendance session.

        Critical validations:
        - User must belong to an organization
        - Audience must belong to user's organization
        - Audience must belong to user's unit
        """

        # Get active organization membership
        org_user = OrganizationUsers.objects.filter(
            user=self.request.user,
            is_active=True
        ).first()

        if not org_user:
            raise PermissionError("User not in organization")

        audience = serializer.validated_data['audience']

        # 🔴 CRITICAL VALIDATION 1:
        # Ensure audience belongs to user's organization
        if audience.organization != org_user.organization:
            raise PermissionError("Audience not in your organization")

        # 🔴 CRITICAL VALIDATION 2:
        # Ensure audience belongs to user's unit
        if audience.unit != org_user.unit:
            raise PermissionError("Audience not in your unit")

        # Save session with enforced organization & unit
        serializer.save(
            organization=org_user.organization,
            unit=audience.unit,
            created_by=self.request.user
        )


    # --------------------------------------------------------
    # ACTIVATE SESSION
    # --------------------------------------------------------
    @action(detail=True, methods=['post'])
    def activate(self, request, pk=None):
        """
        Transitions session from 'draft' → 'active'.
        """

        session = self.get_object()

        if session.status != 'draft':
            return Response({'error': 'Invalid state'}, status=400)

        session.status = 'active'
        session.save()

        return Response({'message': 'Session activated'})


    # --------------------------------------------------------
    # CLOSE SESSION
    # --------------------------------------------------------
    @action(detail=True, methods=['post'])
    def close(self, request, pk=None):
        """
        Transitions session from 'active' → 'closed'.
        """

        session = self.get_object()

        if session.status != 'active':
            return Response({'error': 'Session not active'}, status=400)

        session.status = 'closed'
        session.save()

        return Response({'message': 'Session closed'})
