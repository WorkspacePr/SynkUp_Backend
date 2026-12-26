"""
Invitation Management Views
Handles organization invitation lifecycle
"""
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from ..models import Invitations
from ..serializers import (
    InvitationAcceptSerializer,
    InvitationCreateSerializer,
    InvitationSerializer,
)
from ..services.invitation_service import (
    accept_invitation,
    expire_stale_invitations,
    decline_invitation,
    create_invitation,
    revoke_invitation,
)
from ..services.tenant_context_service import require_tenant_context, validate_tenant_payload_scope
from ..permissions import IsTenantSuperOrUnitAdmin, get_onboarding_viewable_admin_invites


class InvitationViewSet(viewsets.ModelViewSet):
    queryset = Invitations.objects.all()
    http_method_names = ["get", "post", "head", "options"]
    serializer_class = InvitationSerializer
    permission_classes = [IsAuthenticated, IsTenantSuperOrUnitAdmin]

    def get_serializer_class(self):
        if self.action == 'create':
            return InvitationCreateSerializer
        if self.action in {'accept', 'decline'}:
            return InvitationAcceptSerializer
        return InvitationSerializer

    def get_permissions(self):
        if self.action in {'accept', 'decline'}:
            return [AllowAny()]
        return super().get_permissions()

    def get_queryset(self):
        organization = require_tenant_context(self.request)
        expire_stale_invitations(organization=organization)
        return get_onboarding_viewable_admin_invites(self.request.user, organization)

    def create(self, request, *args, **kwargs):
        require_tenant_context(request)
        validate_tenant_payload_scope(request)
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        result, status_code = create_invitation(
            request.user,
            serializer.validated_data,
            request=request,
        )
        if isinstance(result, dict):
            return Response(result, status=status_code)

        return Response(
            InvitationSerializer(result).data,
            status=status_code
        )

    @action(detail=False, methods=['post'])
    def accept(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        result, status_code = accept_invitation(
            serializer.validated_data['token'],
            serializer.validated_data,
            acting_user=request.user if request.user.is_authenticated else None,
            request=request,
        )
        return Response(result, status=status_code)

    @action(detail=False, methods=['post'])
    def decline(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        result, status_code = decline_invitation(
            serializer.validated_data['token'],
            acting_user=request.user if request.user.is_authenticated else None
        )
        return Response(result, status=status_code)

    @action(detail=True, methods=['post'])
    def revoke(self, request, pk=None):
        invitation = self.get_object()
        result, status_code = revoke_invitation(invitation, request.user, request=request)
        return Response(result, status=status_code)
