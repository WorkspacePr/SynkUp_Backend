"""
Settings Management Views
Handles user settings
"""
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated

from ..models import Settings
from ..serializers import SettingsSerializer


class SettingsViewSet(viewsets.ModelViewSet):
    queryset = Settings.objects.all()
    serializer_class = SettingsSerializer
    permission_classes = [IsAuthenticated]
    
    def get_queryset(self):
        return Settings.objects.filter(user=self.request.user)
    
    @action(detail=False, methods=['get'])
    def get_by_key(self, request):
        """Get setting by key"""
        key = request.query_params.get('key')
        try:
            setting = Settings.objects.get(user=request.user, key=key)
            serializer = self.get_serializer(setting)
            return Response(serializer.data)
        except Settings.DoesNotExist:
            return Response({'error': 'Setting not found'}, 
                          status=status.HTTP_404_NOT_FOUND)