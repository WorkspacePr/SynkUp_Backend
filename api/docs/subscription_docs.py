"""
Subscription API Documentation
Using drf-spectacular for OpenAPI schema generation.
"""

from drf_spectacular.utils import OpenApiExample, OpenApiParameter, extend_schema, OpenApiResponse
from rest_framework import serializers

from api.serializers import (
    CreateSubscriptionSerializer,
    OrganizationSubscriptionSerializer,
    BillingSerializer,
)
from api.subscription_serializers import (
    BillingCycleChangeSerializer,
    InvoiceSerializer,
    PaymentMethodSetupSerializer,
    PlanChangeSerializer,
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


# Current tenant subscription and billing UI

TENANT_SUBSCRIPTION_TAG = "Tenant - Subscription & Billing"
TENANT_BEARER_AUTH = [{"bearerAuth": []}]


class SubscriptionUsageDimensionSerializer(serializers.Serializer):
    used = serializers.IntegerField()
    limit = serializers.IntegerField(help_text="Zero means unlimited for plans configured without a cap.")


class SubscriptionUsageSerializer(serializers.Serializer):
    users = SubscriptionUsageDimensionSerializer()
    units = SubscriptionUsageDimensionSerializer()


class PendingSubscriptionChangeSerializer(serializers.Serializer):
    plan = serializers.CharField(allow_null=True)
    billing_cycle = serializers.ChoiceField(choices=["monthly", "annual"], allow_null=True)
    effective_at = serializers.DateTimeField(allow_null=True)


class SubscriptionOverviewResponseSerializer(serializers.Serializer):
    plan = serializers.CharField(allow_null=True)
    status = serializers.ChoiceField(choices=["active", "past_due", "expired", "cancelled", "trial"])
    billing_cycle = serializers.ChoiceField(choices=["monthly", "annual"])
    renewal_or_expiry_date = serializers.DateTimeField(allow_null=True)
    trial_ends_at = serializers.DateTimeField(
        allow_null=True,
        help_text="Trial expiration timestamp. Null when the subscription has no trial period.",
    )
    trial_started_at = serializers.DateTimeField(allow_null=True)
    grace_ends_at = serializers.DateTimeField(allow_null=True)
    cancel_at_period_end = serializers.BooleanField()
    amount = serializers.DecimalField(max_digits=10, decimal_places=2)
    currency = serializers.CharField()
    usage = SubscriptionUsageSerializer()
    feature_tier = serializers.CharField(allow_null=True)
    entitlements = serializers.DictField(child=serializers.BooleanField())
    read_only = serializers.BooleanField()
    enforcement_state = serializers.ChoiceField(choices=["normal", "read_only"])
    pending_change = PendingSubscriptionChangeSerializer(allow_null=True)


class PlanPriceSerializer(serializers.Serializer):
    monthly = serializers.DecimalField(max_digits=10, decimal_places=2)
    annual = serializers.DecimalField(max_digits=10, decimal_places=2)
    currency = serializers.CharField()


class PlanLimitsSerializer(serializers.Serializer):
    users = serializers.IntegerField()
    units = serializers.IntegerField()


class SubscriptionCatalogPlanSerializer(serializers.Serializer):
    id = serializers.CharField()
    name = serializers.CharField()
    feature_tier = serializers.CharField()
    prices = PlanPriceSerializer()
    limits = PlanLimitsSerializer()
    entitlements = serializers.DictField(child=serializers.BooleanField())


class SubscriptionPlanCatalogResponseSerializer(serializers.Serializer):
    results = SubscriptionCatalogPlanSerializer(many=True)


class PaymentMethodSetupResponseSerializer(serializers.Serializer):
    provider = serializers.CharField()
    setup_id = serializers.CharField()
    setup_url = serializers.URLField()
    return_url = serializers.URLField(required=False)


class PaymentMethodDisplaySerializer(serializers.Serializer):
    provider = serializers.CharField()
    brand = serializers.CharField(allow_blank=True)
    last4 = serializers.CharField(max_length=4, allow_blank=True)
    expiry_month = serializers.IntegerField(allow_null=True)
    expiry_year = serializers.IntegerField(allow_null=True)
    is_default = serializers.BooleanField()
    updated_at = serializers.DateTimeField()


class PaymentMethodResponseSerializer(serializers.Serializer):
    payment_method = PaymentMethodDisplaySerializer(allow_null=True)


class InvoicePageResponseSerializer(serializers.Serializer):
    count = serializers.IntegerField()
    next = serializers.URLField(allow_null=True)
    previous = serializers.URLField(allow_null=True)
    results = InvoiceSerializer(many=True)


class BillingWebhookRequestSerializer(serializers.Serializer):
    id = serializers.CharField(help_text="Provider-unique event identifier used for idempotency.")
    type = serializers.CharField(help_text="Provider event type.")
    data = serializers.JSONField()


class BillingWebhookResponseSerializer(serializers.Serializer):
    received = serializers.BooleanField()
    processed = serializers.BooleanField(help_text="False when this provider event was already processed.")


subscription_overview_docs = extend_schema(
    auth=TENANT_BEARER_AUTH,
    tags=[TENANT_SUBSCRIPTION_TAG],
    summary="Get current tenant subscription overview",
    description=(
        "Returns the resolved tenant's plan, subscription state, billing cycle, renewal or expiry date, "
        "price, user and unit usage, limits, entitlements, pending renewal-effective changes, and read-only state. "
        "Only an active tenant Super Admin may access this endpoint."
    ),
    responses={
        200: SubscriptionOverviewResponseSerializer,
        403: OpenApiResponse(description="Active tenant Super Admin role required"),
        404: OpenApiResponse(description="Subscription not found for the resolved tenant"),
    },
)


subscription_plan_catalog_docs = extend_schema(
    auth=[],
    tags=[TENANT_SUBSCRIPTION_TAG],
    summary="List public subscription plans",
    description="Returns the active Basic, Pro, and Enterprise catalog with monthly/annual prices, limits, tiers, and entitlement flags.",
    responses={200: SubscriptionPlanCatalogResponseSerializer},
)


subscription_plan_change_docs = extend_schema(
    auth=TENANT_BEARER_AUTH,
    tags=[TENANT_SUBSCRIPTION_TAG],
    summary="Request a plan change",
    description="Schedules a plan change for the next renewal. It does not immediately replace the current plan.",
    request=PlanChangeSerializer,
    responses={
        202: SubscriptionOverviewResponseSerializer,
        400: OpenApiResponse(description="Validation error or inactive/unknown plan"),
        403: OpenApiResponse(description="Active tenant Super Admin role required"),
        404: OpenApiResponse(description="Subscription not found"),
    },
)


subscription_billing_cycle_docs = extend_schema(
    auth=TENANT_BEARER_AUTH,
    tags=[TENANT_SUBSCRIPTION_TAG],
    summary="Request a billing-cycle change",
    description="Schedules a monthly-to-annual or annual-to-monthly change for the next renewal.",
    request=BillingCycleChangeSerializer,
    responses={
        202: SubscriptionOverviewResponseSerializer,
        400: OpenApiResponse(description="Invalid cycle or subscription already uses the requested cycle"),
        403: OpenApiResponse(description="Active tenant Super Admin role required"),
        404: OpenApiResponse(description="Subscription not found"),
    },
)


payment_method_setup_docs = extend_schema(
    auth=TENANT_BEARER_AUTH,
    tags=[TENANT_SUBSCRIPTION_TAG],
    summary="Start payment-method setup",
    description=(
        "For an active Paystack subscription, returns Paystack's hosted subscription-management link. "
        "Only the primary billing Super Admin can start it. Paystack's manage link does not support a custom "
        "return redirect; the returned return_url is for a frontend Return to SynkUp link. "
        "GET payment-method/setup/{setup_id}/ after the user returns to confirm Paystack's current "
        "subscription authorization. Card numbers and security codes never pass through this API."
    ),
    request=PaymentMethodSetupSerializer,
    examples=[OpenApiExample('Setup request', value={'return_url': 'https://app.example.com/dashboard/subscription'}, request_only=True),
              OpenApiExample('Setup response', value={'provider': 'paystack', 'setup_id': 'd8f72731-bf9b-497f-a8c6-c6f03646ced0', 'setup_url': 'https://paystack.com/manage/subscriptions/...', 'return_url': 'https://app.example.com/dashboard/subscription?payment_method_setup_id=d8f72731-bf9b-497f-a8c6-c6f03646ced0'}, response_only=True, status_codes=['201'])],
    responses={201: PaymentMethodSetupResponseSerializer, 400: OpenApiResponse(description="Invalid return URL"), 403: OpenApiResponse(description="Active tenant Super Admin role required")},
)


payment_method_docs = extend_schema(
    auth=TENANT_BEARER_AUTH,
    tags=[TENANT_SUBSCRIPTION_TAG],
    summary="Get payment-method display metadata",
    description="Returns safe provider metadata only: brand, last four digits, expiry, default state, and update time.",
    responses={200: PaymentMethodResponseSerializer, 403: OpenApiResponse(description="Active tenant Super Admin role required")},
)


invoice_list_docs = extend_schema(
    auth=TENANT_BEARER_AUTH,
    tags=[TENANT_SUBSCRIPTION_TAG],
    summary="List tenant invoices",
    description="Returns a tenant-isolated, newest-first page of invoices and authorized application download paths.",
    parameters=[
        OpenApiParameter("page", int, OpenApiParameter.QUERY, description="Page number."),
        OpenApiParameter("page_size", int, OpenApiParameter.QUERY, description="Results per page; maximum 100."),
    ],
    responses={200: InvoicePageResponseSerializer, 403: OpenApiResponse(description="Active tenant Super Admin role required")},
)


invoice_download_docs = extend_schema(
    auth=TENANT_BEARER_AUTH,
    tags=[TENANT_SUBSCRIPTION_TAG],
    summary="Download an invoice or receipt",
    description="Validates tenant ownership and redirects to the provider's HTTPS invoice or receipt URL.",
    responses={
        302: OpenApiResponse(description="Redirect to the authorized provider-hosted invoice or receipt"),
        403: OpenApiResponse(description="Active tenant Super Admin role required"),
        404: OpenApiResponse(description="Invoice not found in this tenant or no download is available"),
    },
)


billing_webhook_docs = extend_schema(
    tags=[TENANT_SUBSCRIPTION_TAG],
    summary="Receive a billing-provider webhook",
    description=(
        "Public provider callback protected by an HMAC signature. Provider event IDs are stored under a unique "
        "constraint, making repeated deliveries idempotent. Sensitive raw payment fields are discarded."
    ),
    parameters=[OpenApiParameter("X-Billing-Signature", str, OpenApiParameter.HEADER, required=True, description="Lowercase hexadecimal HMAC-SHA256 of the exact raw request body for the mock provider.")],
    request=BillingWebhookRequestSerializer,
    responses={200: BillingWebhookResponseSerializer, 400: OpenApiResponse(description="Invalid signature, payload, event ID, or event type")},
    examples=[
        OpenApiExample(
            "Payment method updated",
            value={"id": "evt_123", "type": "payment_method.updated", "data": {"organization_id": 42, "customer_ref": "cus_123", "payment_method": {"ref": "pm_123", "brand": "visa", "last4": "4242", "expiry_month": 12, "expiry_year": 2030}}},
            request_only=True,
        )
    ],
    auth=[],
)
