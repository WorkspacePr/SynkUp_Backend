from rest_framework import serializers

from api.models import Invoice


class PlanChangeSerializer(serializers.Serializer):
    plan = serializers.CharField(max_length=100)


class BillingCycleChangeSerializer(serializers.Serializer):
    billing_cycle = serializers.ChoiceField(choices=['monthly', 'annual'])


class PaymentMethodSetupSerializer(serializers.Serializer):
    return_url = serializers.URLField(required=False)


class InvoiceSerializer(serializers.ModelSerializer):
    download_path = serializers.SerializerMethodField()
    receipt_url = serializers.CharField(source='provider_receipt_url', allow_blank=True)

    class Meta:
        model = Invoice
        fields = [
            'invoice_id', 'number', 'status', 'currency', 'amount_due', 'amount_paid',
            'period_start', 'period_end', 'issued_at', 'paid_at', 'download_path', 'receipt_url',
        ]

    def get_download_path(self, obj) -> str:
        return f"/api/subscription/invoices/{obj.invoice_id}/download"
