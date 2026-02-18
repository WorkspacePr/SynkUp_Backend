from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from django.utils import timezone

from ...models import (
    Organizations,
    OrganizationSubscription,
    OrganizationUsers,
    OrganizationModules,
    ActivityLogs,
    Plan
)

from ...serializers import OrganizationSerializer
from ...permissions import IsSystemAdmin


def can_transition(current, new):
    allowed = {
        'trial': ['active', 'deleted'],
        'active': ['suspended', 'expired', 'deleted'],
        'suspended': ['active', 'deleted'],
        'expired': ['active', 'deleted'],
    }
    return new in allowed.get(current, [])


class SystemAdminOrganizationViewSet(viewsets.ModelViewSet):
    """
    System Admin Tenant Management
    Controls lifecycle of organizations
    """

    queryset = Organizations.objects.exclude(status='deleted')
    serializer_class = OrganizationSerializer
    permission_classes = [IsSystemAdmin]

    def list(self, request):
        organizations = Organizations.objects.all().order_by('-created_at')

        data = []

        for org in organizations:
            subscription = OrganizationSubscription.objects.filter(
                organization=org
            ).first()

            data.append({
                "id": org.organization_id,
                "name": org.name,
                "subdomain": org.subdomain,
                "status": org.status,
                "plan": subscription.plan if subscription else None,
                "created_at": org.created_at
            })

        return Response(data)

    def retrieve(self, request, pk=None):
        org = self.get_object()

        subscription = OrganizationSubscription.objects.filter(
            organization=org
        ).first()

        admins = OrganizationUsers.objects.filter(
            organization=org,
            is_active=True
        )

        modules = OrganizationModules.objects.filter(
            organization=org
        )

        return Response({
            "organization": OrganizationSerializer(org).data,
            "billing": {
                "plan": subscription.plan if subscription else None,
                "status": subscription.status if subscription else None,
                "trial_ends_at": subscription.trial_ends_at if subscription else None,
                "next_billing_date": subscription.next_billing_date if subscription else None,
            },
            "admins": [
                {
                    "user_id": admin.user.user_id,
                    "email": admin.user.email,
                    "is_active": admin.is_active
                }
                for admin in admins
            ],
            "modules": [
                {
                    "module": mod.module.name,
                    "enabled": mod.is_enabled
                }
                for mod in modules
            ]
        })

    def create(self, request):
        serializer = OrganizationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        organization = serializer.save(status='active')

        default_plan = Plan.objects.filter(plan="free").first()

        if not default_plan:
            raise Exception("Default free plan not found")

        # Attach subscription
        OrganizationSubscription.objects.create(
            organization=organization,
            plan=default_plan,
            status="active",
            trial_ends_at=timezone.now() + timezone.timedelta(days=14)
        )

        ActivityLogs.objects.create(
            user=request.user,
            action=f"System Admin created organization {organization.name}",
            log_type="organization",
            timestamp=timezone.now().isoformat()
        )

        return Response(
            {"message": "Organization created successfully"},
            status=status.HTTP_201_CREATED
        )

    def update(self, request, pk=None, *args, **kwargs):
        partial = kwargs.pop('partial', False)
        org = self.get_object()

        serializer = OrganizationSerializer(
            org,
            data=request.data,
            partial=partial
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()

        ActivityLogs.objects.create(
            user=request.user,
            action=f"Edited organization {org.name}",
            log_type="organization",
            timestamp=timezone.now().isoformat()
        )

        return Response({"message": "Organization updated"})

    @action(detail=True, methods=['post'])
    def suspend(self, request, pk=None):
        org = self.get_object()

        if org.status == 'deleted':
            return Response(
                {"error": "Deleted organization cannot be suspended"},
                status=400
            )

        org.status = 'suspended'
        org.save()

        ActivityLogs.objects.create(
            user=request.user,
            action=f"Suspended organization {org.name}",
            log_type="organization",
            timestamp=timezone.now().isoformat()
        )

        return Response({"message": "Organization suspended"})

    @action(detail=True, methods=['post'])
    def reactivate(self, request, pk=None):
        org = self.get_object()

        if org.status not in ['suspended', 'expired']:
            return Response(
                {"error": "Only suspended or expired organizations can be reactivated"},
                status=400
            )

        org.status = 'active'
        org.save()

        return Response({"message": "Organization reactivated"})

    def destroy(self, request, *args, **kwargs):
        org = self.get_object()

        if org.status == 'deleted':
            return Response(
                {"error": "Already deleted"},
                status=status.HTTP_400_BAD_REQUEST
            )

        org.status = 'deleted'
        org.save()

        ActivityLogs.objects.create(
            user=request.user,
            action=f"Scheduled deletion for organization {org.name}",
            log_type="organization",
            timestamp=timezone.now().isoformat()
        )

        return Response(
            {"message": "Organization marked for deletion"},
            status=status.HTTP_200_OK
        )
