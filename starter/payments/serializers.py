from decimal import Decimal

from rest_framework import serializers


class PaymentWebhookSerializer(serializers.Serializer):
    event_id = serializers.CharField(max_length=100, allow_blank=False, trim_whitespace=True)
    event = serializers.ChoiceField(choices=("payment.success",))
    order_id = serializers.IntegerField(min_value=1)
    amount = serializers.DecimalField(
        max_digits=10, decimal_places=2, min_value=Decimal("0.01")
    )
