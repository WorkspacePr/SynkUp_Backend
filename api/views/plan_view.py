"""
Plan Views
Handles subscription plans and pricing
"""

from django.db.models import DecimalField, Q, Sum, Value
from django.db.models.functions import Coalesce
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response

from ..models import Plan, Billing, Modules
from ..permissions import IsSystemAdmin
from ..serializers import (
    PlanSerializer,
    PlanOptionSerializer,
    PlanCreateSerializer,
    ModuleSerializer,
)
from ..services.platform_audit_service import log_platform_action


@extend_schema_view(
    list=extend_schema(tags=["System Admin - Plans"]),
    retrieve=extend_schema(tags=["System Admin - Plans"]),
    create=extend_schema(tags=["System Admin - Plans"]),
    update=extend_schema(tags=["System Admin - Plans"]),
    partial_update=extend_schema(tags=["System Admin - Plans"]),
    destroy=extend_schema(tags=["System Admin - Plans"]),
    toggle_status=extend_schema(tags=["System Admin - Plans"]),
    organizations=extend_schema(tags=["System Admin - Plans"]),
    statistics=extend_schema(tags=["System Admin - Plans"]),
    update_pricing=extend_schema(tags=["System Admin - Plans"]),
    active_plans=extend_schema(tags=["System Admin - Plans"]),
    modules=extend_schema(tags=["System Admin - Plans"]),
    options=extend_schema(
        tags=["System Admin - Plans"],
        responses={200: PlanOptionSerializer(many=True)}
    ),
)
class PlanViewSet(viewsets.ModelViewSet):
    """
    ViewSet for managing subscription plans

    Provides:
    - List/Create/Update/Delete subscription plans
    - Toggle plan active status (suspend/activate)
    - Plan statistics and organization counts
    """

    queryset = Plan.objects.prefetch_related("modules")
    serializer_class = PlanSerializer
    permission_classes = [IsSystemAdmin]
    lookup_field = "plan"  # Use plan name as lookup instead of ID

    def get_serializer_class(self):
        if self.action in ["create", "update", "partial_update"]:
            return PlanCreateSerializer
        return PlanSerializer

    def get_queryset(self):
        """
        Optionally filter by active status
        Query params:
        - active: true/false (optional)
        """
        queryset = Plan.objects.prefetch_related("modules")

        active_filter = self.request.query_params.get("active", None)
        if active_filter is not None:
            is_active = active_filter.lower() == "true"
            queryset = queryset.filter(is_active=is_active)

        return queryset

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        plan = serializer.save()
        log_platform_action(
            actor_user=request.user,
            action="Created plan from system admin",
            action_category="plan",
            target_entity_type="plan",
            target_entity_id=plan.plan,
            target_display=plan.plan,
            result="success",
            request=request,
            after_data={
                "is_active": plan.is_active,
                "amount_monthly": str(plan.amount_monthly),
                "amount_yearly": str(plan.amount_yearly),
            },
        )
        return Response(
            PlanSerializer(plan).data,
            status=status.HTTP_201_CREATED
        )

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop("partial", False)
        plan_obj = self.get_object()
        before_data = {
            "is_active": plan_obj.is_active,
            "amount_monthly": str(plan_obj.amount_monthly),
            "amount_yearly": str(plan_obj.amount_yearly),
            "max_units_allowed": plan_obj.max_units_allowed,
            "max_users_allowed": plan_obj.max_users_allowed,
        }
        serializer = self.get_serializer(
            plan_obj,
            data=request.data,
            partial=partial
        )
        serializer.is_valid(raise_exception=True)
        plan_obj = serializer.save()
        log_platform_action(
            actor_user=request.user,
            action="Updated plan from system admin",
            action_category="plan",
            target_entity_type="plan",
            target_entity_id=plan_obj.plan,
            target_display=plan_obj.plan,
            result="success",
            request=request,
            before_data=before_data,
            after_data={
                "is_active": plan_obj.is_active,
                "amount_monthly": str(plan_obj.amount_monthly),
                "amount_yearly": str(plan_obj.amount_yearly),
                "max_units_allowed": plan_obj.max_units_allowed,
                "max_users_allowed": plan_obj.max_users_allowed,
            },
        )
        return Response(PlanSerializer(plan_obj).data)

    @action(detail=True, methods=["post"])
    def toggle_status(self, request, plan=None):
        """
        Toggle plan active status (suspend/activate)

        Can only suspend if organization_count is 0
        Can activate anytime
        """
        plan_obj  = self.get_object()

        # If trying to suspend (is_active=True -> False)
        if plan_obj.is_active:
            # Check if can suspend
            if not plan_obj.can_suspend():
                log_platform_action(
                    actor_user=request.user,
                    action="Failed to archive plan from system admin",
                    action_category="plan",
                    target_entity_type="plan",
                    target_entity_id=plan_obj.plan,
                    target_display=plan_obj.plan,
                    result="failed",
                    reason="Plan still has active organizations",
                    request=request,
                    before_data={"organization_count": plan_obj.organization_count, "is_active": plan_obj.is_active},
                )
                return Response(
                    {
                        "error": f"Cannot suspend plan. {plan_obj.organization_count} organizations are still using this plan.",
                        "organization_count": plan_obj.organization_count,
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            plan_obj.is_active = False
            plan_obj.save()
            log_platform_action(
                actor_user=request.user,
                action="Archived plan from system admin",
                action_category="plan",
                target_entity_type="plan",
                target_entity_id=plan_obj.plan,
                target_display=plan_obj.plan,
                result="success",
                request=request,
                before_data={"is_active": True},
                after_data={"is_active": False},
            )

            return Response(
                {
                    "message": f"{plan_obj.plan.title()} plan suspended successfully",
                    "plan": plan_obj.plan,
                    "is_active": plan_obj.is_active,
                }
            )

        # If activating (is_active=False -> True)
        else:
            plan_obj.is_active = True
            plan_obj.save()
            log_platform_action(
                actor_user=request.user,
                action="Activated plan from system admin",
                action_category="plan",
                target_entity_type="plan",
                target_entity_id=plan_obj.plan,
                target_display=plan_obj.plan,
                result="success",
                request=request,
                before_data={"is_active": False},
                after_data={"is_active": True},
            )

            return Response(
                {
                    "message": f"{plan_obj.plan.title()} plan activated successfully",
                    "plan": plan_obj.plan,
                    "is_active": plan_obj.is_active,
                }
            )

    def destroy(self, request, *args, **kwargs):
        """
        Delete a subscription plan

        Can only delete if organization_count is 0
        """
        plan = self.get_object()

        # Check if can delete
        if not plan.can_delete():
            log_platform_action(
                actor_user=request.user,
                action="Failed to delete plan from system admin",
                action_category="plan",
                target_entity_type="plan",
                target_entity_id=plan.plan,
                target_display=plan.plan,
                result="failed",
                reason="Plan still has active organizations",
                request=request,
                before_data={"organization_count": plan.organization_count},
            )
            return Response(
                {
                    "error": f"Cannot delete plan. {plan.organization_count} organizations are still using this plan.",
                    "organization_count": plan.organization_count,
                    "suggestion": "Please move all organizations to another plan before deleting.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        plan_name = plan.plan
        before_data = {
            "is_active": plan.is_active,
            "organization_count": plan.organization_count,
        }
        plan.delete()
        log_platform_action(
            actor_user=request.user,
            action="Deleted plan from system admin",
            action_category="plan",
            target_entity_type="plan",
            target_entity_id=plan_name,
            target_display=plan_name,
            result="success",
            request=request,
            before_data=before_data,
        )

        return Response(
            {"message": f"{plan_name.title()} plan deleted successfully"},
            status=status.HTTP_204_NO_CONTENT,
        )

    @action(detail=True, methods=["get"])
    def organizations(self, request, plan=None):
        """
        Get list of organizations subscribed to this plan

        Returns:
        - Organization details
        - Billing status
        """
        plan = self.get_object()

        # Get all billings for this plan
        billings = (
            Billing.objects.filter(plan=plan)
            .select_related("organization")
            .order_by("-billing_date_dt")
        )

        # Get unique organizations (latest billing per org)
        seen_orgs = set()
        org_list = []

        for billing in billings:
            if billing.organization.organization_id not in seen_orgs:
                seen_orgs.add(billing.organization.organization_id)
                org_list.append(
                    {
                        "organization_id": billing.organization.organization_id,
                        "organization_name": billing.organization.name,
                        "payment_status": billing.payment_status,
                        "billing_cycle": billing.billing_cycle,
                        "last_payment_date": billing.last_payment_date,
                        "next_billing_date": billing.next_billing_date,
                        "amount": float(billing.amount) if billing.amount else 0,
                    }
                )

        return Response(
            {
                "plan": plan.plan,
                "organization_count": plan.organization_count,
                "organizations": org_list,
            }
        )

    @action(detail=False, methods=["get"])
    def statistics(self, request):
        """
        Get statistics across all subscription plans

        Returns:
        - Total plans
        - Active plans
        - Suspended plans
        - Total organizations across all plans
        - Revenue by plan
        """
        all_plans = list(self.get_queryset())

        total_plans = len(all_plans)
        active_plans = sum(1 for plan in all_plans if plan.is_active)
        suspended_plans = total_plans - active_plans
        total_organizations = sum(plan.organization_count for plan in all_plans)

        revenue_rows = Billing.objects.filter(
            payment_status="paid",
            plan_id__in=[plan.pk for plan in all_plans],
        ).values("plan_id").annotate(
            monthly_revenue=Coalesce(
                Sum("amount", filter=Q(billing_cycle="monthly")),
                Value(0),
                output_field=DecimalField(max_digits=12, decimal_places=2),
            ),
            yearly_revenue=Coalesce(
                Sum("amount", filter=Q(billing_cycle="yearly")),
                Value(0),
                output_field=DecimalField(max_digits=12, decimal_places=2),
            ),
        )
        revenue_by_plan = {
            row["plan_id"]: row
            for row in revenue_rows
        }

        # Revenue breakdown by plan
        revenue_breakdown = []
        for plan in all_plans:
            revenue = revenue_by_plan.get(plan.pk, {})
            monthly_revenue = float(revenue.get("monthly_revenue") or 0)
            yearly_revenue = float(revenue.get("yearly_revenue") or 0)

            revenue_breakdown.append(
                {
                    "plan": plan.plan,
                    "is_active": plan.is_active,
                    "organization_count": plan.organization_count,
                    "monthly_revenue": monthly_revenue,
                    "yearly_revenue": yearly_revenue,
                    "total_revenue": monthly_revenue + yearly_revenue,
                    "amount_monthly": float(plan.amount_monthly),
                    "amount_yearly": float(plan.amount_yearly),
                }
            )

        return Response(
            {
                "total_plans": total_plans,
                "active_plans": active_plans,
                "suspended_plans": suspended_plans,
                "total_organizations": total_organizations,
                "revenue_breakdown": revenue_breakdown,
            }
        )

    @action(detail=True, methods=["post"])
    def update_pricing(self, request, plan=None):
        """
        Update pricing for a subscription plan

        Body params:
        - amount_monthly: New monthly price (optional)
        - amount_yearly: New yearly price (optional)
        """
        plan = self.get_object()

        amount_monthly = request.data.get("amount_monthly")
        amount_yearly = request.data.get("amount_yearly")

        if not amount_monthly and not amount_yearly:
            log_platform_action(
                actor_user=request.user,
                action="Failed plan pricing update from system admin",
                action_category="plan",
                target_entity_type="plan",
                target_entity_id=plan.plan,
                target_display=plan.plan,
                result="failed",
                reason="No pricing values provided",
                request=request,
            )
            return Response(
                {
                    "error": "At least one of amount_monthly or amount_yearly is required"
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Update pricing
        before_data = {
            "amount_monthly": str(plan.amount_monthly),
            "amount_yearly": str(plan.amount_yearly),
        }
        if amount_monthly:
            plan.amount_monthly = amount_monthly

        if amount_yearly:
            plan.amount_yearly = amount_yearly

        plan.save()
        log_platform_action(
            actor_user=request.user,
            action="Updated plan pricing from system admin",
            action_category="plan",
            target_entity_type="plan",
            target_entity_id=plan.plan,
            target_display=plan.plan,
            result="success",
            request=request,
            before_data=before_data,
            after_data={
                "amount_monthly": str(plan.amount_monthly),
                "amount_yearly": str(plan.amount_yearly),
            },
        )

        return Response(
            {
                "message": f"Pricing updated for {plan.plan.title()} plan",
                "plan": plan.plan,
                "amount_monthly": float(plan.amount_monthly),
                "amount_yearly": float(plan.amount_yearly),
            }
        )

    @action(detail=False, methods=["get"])
    def active_plans(self, request):
        """
        Get only active subscription plans
        Useful for displaying available plans to users
        """
        active_plans = self.get_queryset().filter(is_active=True)
        serializer = PlanSerializer(active_plans, many=True)
        return Response(serializer.data)

    @action(detail=True, methods=["get", "post"], url_path="modules")
    def modules(self, request, plan=None):
        current_plan = self.get_object()

        if request.method == "GET":
            selected_modules = current_plan.modules.order_by("module_name")
            available_modules = Modules.objects.filter(
                is_active=True
            ).order_by("module_name")

            return Response({
                "plan": current_plan.plan,
                "selected_count": selected_modules.count(),
                "selected_module_ids": list(
                    selected_modules.values_list("module_id", flat=True)
                ),
                "selected_modules": ModuleSerializer(selected_modules, many=True).data,
                "available_modules": ModuleSerializer(available_modules, many=True).data,
            })

        module_ids = request.data.get("module_ids", [])
        if not isinstance(module_ids, list):
            return Response(
                {"error": "module_ids must be a list"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        selected_modules = Modules.objects.filter(
            module_id__in=module_ids,
            is_active=True
        )

        if selected_modules.count() != len(set(module_ids)):
            return Response(
                {"error": "One or more module_ids are invalid or inactive"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        current_plan.modules.set(selected_modules)
        log_platform_action(
            actor_user=request.user,
            action="Updated plan modules from system admin",
            action_category="plan",
            target_entity_type="plan",
            target_entity_id=current_plan.plan,
            target_display=current_plan.plan,
            result="success",
            request=request,
            after_data={
                "module_ids": list(
                    selected_modules.order_by("module_id").values_list("module_id", flat=True)
                )
            },
        )

        return Response({
            "message": f"Modules updated for {current_plan.plan.title()} plan",
            "plan": current_plan.plan,
            "selected_count": selected_modules.count(),
            "selected_module_ids": list(
                selected_modules.order_by("module_id").values_list("module_id", flat=True)
            ),
            "selected_modules": ModuleSerializer(selected_modules, many=True).data,
        })

    @action(detail=False, methods=["get"], url_path="options")
    def options(self, request):
        """
        Return plan options for system admin selectors.

        Response shape:
        - id: plan identifier
        - name: human-readable plan name
        """
        plans = Plan.objects.filter(is_active=True).order_by("plan")
        serializer = PlanOptionSerializer(plans, many=True)
        return Response(serializer.data)
