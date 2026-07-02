"""
Subscription API Documentation
Using drf-spectacular for OpenAPI schema generation.
"""

from drf_spectacular.utils import extend_schema, OpenApiResponse
from rest_framework import serializers

from api.serializers import (
    CreateSubscriptionSerializer,
    OrganizationSubscriptionSerializer,
    BillingSerializer,
)


class SubscriptionSimpleMessageResponse(serializers.Serializer):
    message = serializers.CharField()


class OrganizationAccessResponse(serializers.Serializer):
    access = serializers.BooleanField()
    reason = serializers.CharField()
    plan = serializers.CharField(required=False, allow_null=True)
    status = serializers.CharField(required=False, allow_null=True)


class UpsertSubscriptionResponse(serializers.Serializer):
    action = serializers.ChoiceField(choices=["created", "updated"])
    message = serializers.CharField()
    subscription = OrganizationSubscriptionSerializer()


list_subscriptions_docs = extend_schema(
    tags=["Subscriptions"],
    summary="List organization subscriptions",
    description="Returns the subscription records visible to the current request context.",
    responses={200: OrganizationSubscriptionSerializer(many=True)},
)


retrieve_subscription_docs = extend_schema(
    tags=["Subscriptions"],
    summary="Retrieve an organization subscription",
    description="Returns the details for a single organization subscription.",
    responses={200: OrganizationSubscriptionSerializer},
)


create_subscription_docs = extend_schema(
    tags=["Subscriptions"],
    summary="Create or update an organization subscription",
    description=(
        "Upsert endpoint for organization subscriptions. "
        "If the organization does not yet have a subscription, this creates one. "
        "If a subscription already exists for the organization, this updates it "
        "with the new plan and active subscription state."
    ),
    request=CreateSubscriptionSerializer,
    responses={
        201: UpsertSubscriptionResponse,
        200: UpsertSubscriptionResponse,
        403: OpenApiResponse(description="Access denied"),
        404: OpenApiResponse(description="Organization or plan not found"),
    },
)


cancel_subscription_docs = extend_schema(
    tags=["Subscriptions"],
    summary="Cancel an organization subscription",
    description="Cancels the targeted organization subscription and returns a confirmation message.",
    responses={200: SubscriptionSimpleMessageResponse},
)


organization_access_docs = extend_schema(
    tags=["Subscriptions"],
    summary="Check if user can access an organization",
    description="Returns whether the current user can access the requested organization based on subscription and access state.",
    responses={200: OrganizationAccessResponse},
)


current_subscription_docs = extend_schema(
    tags=["Subscriptions"],
    summary="Get current subscription for an organization",
    description="Returns the active or current subscription associated with the resolved organization.",
    responses={
        200: OrganizationSubscriptionSerializer,
        403: OpenApiResponse(description="Access denied"),
        404: OpenApiResponse(description="Subscription not found"),
    },
)


list_billing_docs = extend_schema(
    tags=["Billing"],
    summary="List billing records",
    description="Returns billing records available to the current request context.",
    responses={200: BillingSerializer(many=True)},
)


retrieve_billing_docs = extend_schema(
    tags=["Billing"],
    summary="Retrieve a billing record",
    description="Returns the details for a single billing record.",
    responses={200: BillingSerializer},
)


process_payment_docs = extend_schema(
    tags=["Billing"],
    summary="Process payment for a billing record",
    description="Processes a payment attempt for the targeted billing record using the provided payment method details.",
    request=serializers.Serializer,
    responses={
        200: OpenApiResponse(description="Payment processed successfully"),
        400: OpenApiResponse(description="payment_method is required"),
    },
)
