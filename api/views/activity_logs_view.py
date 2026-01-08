"""
Activity Logs Views
Handles activity logging and history
"""
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated

from ..models import ActivityLogs
from ..serializers import ActivityLogSerializer


class ActivityLogViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = ActivityLogs.objects.all()
    serializer_class = ActivityLogSerializer
    permission_classes = [IsAuthenticated]
    
    def get_queryset(self):
        if self.request.user.is_superuser:
            return ActivityLogs.objects.all().order_by('-log_id')
        return ActivityLogs.objects.filter(
            user=self.request.user
        ).order_by('-log_id')
    
    @action(detail=False, methods=['get'])
    def recent(self, request):
        """Get recent activity logs"""
        logs = self.get_queryset()[:50]
        serializer = self.get_serializer(logs, many=True)
        return Response(serializer.data)