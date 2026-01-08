"""
System Management Views
Handles system health and configuration
"""
from rest_framework import viewsets
from rest_framework.permissions import IsAuthenticated

from ..models import SystemHealth, SystemConfigurations
from ..serializers import SystemHealthSerializer, SystemConfigurationSerializer


class SystemHealthViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = SystemHealth.objects.all()
    serializer_class = SystemHealthSerializer
    permission_classes = [IsAuthenticated]


class SystemConfigurationViewSet(viewsets.ModelViewSet):
    queryset = SystemConfigurations.objects.all()
    serializer_class = SystemConfigurationSerializer
    permission_classes = [IsAuthenticated]