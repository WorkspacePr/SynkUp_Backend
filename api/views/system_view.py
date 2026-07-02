"""
System Management Views
Handles system health and configuration
"""
from rest_framework import viewsets

from ..models import SystemHealth, SystemConfigurations
from ..serializers import SystemHealthSerializer, SystemConfigurationSerializer
from ..permissions import IsPlatformAdmin
from ..services.platform_audit_service import log_platform_action


class SystemHealthViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = SystemHealth.objects.all()
    serializer_class = SystemHealthSerializer
    permission_classes = [IsPlatformAdmin]

    def permission_denied(self, request, message=None, code=None):
        if getattr(request.user, "is_authenticated", False):
            log_platform_action(
                actor_user=request.user,
                action="Denied system health access",
                action_category="system_health",
                target_entity_type="system_health",
                result="denied",
                reason=message or "Access denied",
                request=request,
            )
        super().permission_denied(request, message=message, code=code)

    def list(self, request, *args, **kwargs):
        response = super().list(request, *args, **kwargs)
        log_platform_action(
            actor_user=request.user,
            action="Viewed system health list",
            action_category="system_health",
            target_entity_type="system_health",
            result="success",
            request=request,
            metadata={"record_count": len(response.data)},
        )
        return response

    def retrieve(self, request, *args, **kwargs):
        instance = self.get_object()
        response = super().retrieve(request, *args, **kwargs)
        log_platform_action(
            actor_user=request.user,
            action="Viewed system health record",
            action_category="system_health",
            target_entity_type="system_health",
            target_entity_id=instance.health_id,
            target_display=instance.service_name,
            result="success",
            request=request,
            after_data={"status": instance.status},
        )
        return response


class SystemConfigurationViewSet(viewsets.ModelViewSet):
    queryset = SystemConfigurations.objects.all()
    serializer_class = SystemConfigurationSerializer
    permission_classes = [IsPlatformAdmin]

    def permission_denied(self, request, message=None, code=None):
        if getattr(request.user, "is_authenticated", False):
            log_platform_action(
                actor_user=request.user,
                action="Denied system configuration access",
                action_category="system_configuration",
                target_entity_type="system_configuration",
                result="denied",
                reason=message or "Access denied",
                request=request,
            )
        super().permission_denied(request, message=message, code=code)

    def create(self, request, *args, **kwargs):
        response = super().create(request, *args, **kwargs)
        instance = SystemConfigurations.objects.get(pk=response.data["config_id"])
        log_platform_action(
            actor_user=request.user,
            action="Created system configuration",
            action_category="system_configuration",
            target_entity_type="system_configuration",
            target_entity_id=instance.config_id,
            target_display=instance.key,
            result="success",
            request=request,
            after_data={"key": instance.key, "value": instance.value},
        )
        return response

    def update(self, request, *args, **kwargs):
        partial = kwargs.get("partial", False)
        instance = self.get_object()
        before_data = {"key": instance.key, "value": instance.value}
        response = super().update(request, *args, **kwargs)
        instance.refresh_from_db()
        log_platform_action(
            actor_user=request.user,
            action="Updated system configuration",
            action_category="system_configuration",
            target_entity_type="system_configuration",
            target_entity_id=instance.config_id,
            target_display=instance.key,
            result="success",
            request=request,
            before_data=before_data,
            after_data={"key": instance.key, "value": instance.value, "partial": partial},
        )
        return response

    def destroy(self, request, *args, **kwargs):
        instance = self.get_object()
        before_data = {"key": instance.key, "value": instance.value}
        config_id = instance.config_id
        key = instance.key
        response = super().destroy(request, *args, **kwargs)
        log_platform_action(
            actor_user=request.user,
            action="Deleted system configuration",
            action_category="system_configuration",
            target_entity_type="system_configuration",
            target_entity_id=config_id,
            target_display=key,
            result="success",
            request=request,
            before_data=before_data,
        )
        return response
