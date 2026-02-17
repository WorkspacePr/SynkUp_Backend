from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated

from ..models import (
    AttendanceSession,
    OrganizationUsers,
    OrganizationModules,
)

class AttendanceSessionViewSet(viewsets.ModelViewSet):

    serializer_class = AttendanceSessionSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return AttendanceSession.objects.filter(
            organization__organizationusers__user=self.request.user
        ).distinct()

    def perform_create(self, serializer):

        org_user = OrganizationUsers.objects.filter(
            user=self.request.user,
            is_active=True
        ).first()

        if not org_user:
            raise PermissionError("User not in organization")

        audience = serializer.validated_data['audience']

        # 🔴 CRITICAL VALIDATIONS
        if audience.organization != org_user.organization:
            raise PermissionError("Audience not in your organization")

        if audience.unit != org_user.unit:
            raise PermissionError("Audience not in your unit")

        serializer.save(
            organization=org_user.organization,
            unit=audience.unit,
            created_by=self.request.user
        )

    # -----------------------------
    # Activate Session
    # -----------------------------
    @action(detail=True, methods=['post'])
    def activate(self, request, pk=None):

        session = self.get_object()

        if session.status != 'draft':
            return Response({'error': 'Invalid state'}, status=400)

        session.status = 'active'
        session.save()

        return Response({'message': 'Session activated'})

    # -----------------------------
    # Close Session
    # -----------------------------
    @action(detail=True, methods=['post'])
    def close(self, request, pk=None):

        session = self.get_object()

        if session.status != 'active':
            return Response({'error': 'Session not active'}, status=400)

        session.status = 'closed'
        session.save()

        return Response({'message': 'Session closed'})
