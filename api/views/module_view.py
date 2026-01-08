"""
Module Management Views
Handles system modules
"""
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated

from ..models import Modules
from ..serializers import ModuleSerializer


class ModuleViewSet(viewsets.ModelViewSet):
    queryset = Modules.objects.all()
    serializer_class = ModuleSerializer
    permission_classes = [IsAuthenticated]
    
    @action(detail=False, methods=['get'])
    def available(self, request):
        """Get available modules"""
        modules = Modules.objects.filter(is_active=True)
        serializer = self.get_serializer(modules, many=True)
        return Response(serializer.data)