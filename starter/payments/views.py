import hmac

from django.conf import settings
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from payments.serializers import PaymentWebhookSerializer
from payments.services import (
    AmountMismatch,
    OrderNotFound,
    OrderNotPending,
    PayBuddyUnavailable,
    WebhookEventConflict,
    process_payment_event,
    register_payment,
)


class PaymentWebhookView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request):
        secret = getattr(settings, "PAYBUDDY_WEBHOOK_SECRET", "")
        if secret and not hmac.compare_digest(
            request.headers.get("X-Webhook-Secret", ""), secret
        ):
            return Response(
                {"received": False, "error": "invalid_webhook_secret"},
                status=status.HTTP_403_FORBIDDEN,
            )

        serializer = PaymentWebhookSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        data = serializer.validated_data
        try:
            created = process_payment_event(
                event_id=data["event_id"],
                event_type=data["event"],
                order_id=data["order_id"],
                amount=data["amount"],
            )
        except OrderNotFound:
            return Response(
                {"received": False, "error": "order_not_found"},
                status=status.HTTP_404_NOT_FOUND,
            )
        except AmountMismatch:
            return Response(
                {"received": False, "error": "amount_mismatch"},
                status=status.HTTP_409_CONFLICT,
            )
        except OrderNotPending:
            return Response(
                {"received": False, "error": "order_not_pending"},
                status=status.HTTP_409_CONFLICT,
            )
        except WebhookEventConflict:
            return Response(
                {"received": False, "error": "event_id_conflict"},
                status=status.HTTP_409_CONFLICT,
            )

        body = {"received": True}
        if not created:
            body["duplicate"] = True
        return Response(body, status=status.HTTP_200_OK)


class StartPaymentView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request, order_id):
        try:
            payment = register_payment(order_id)
        except OrderNotFound:
            return Response(
                {"error": "order_not_found"}, status=status.HTTP_404_NOT_FOUND
            )
        except OrderNotPending:
            return Response(
                {"error": "order_not_pending"}, status=status.HTTP_409_CONFLICT
            )
        except PayBuddyUnavailable:
            return Response(
                {"error": "paybuddy_unavailable"},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        return Response(payment, status=status.HTTP_201_CREATED)
