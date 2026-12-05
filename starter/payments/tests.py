from unittest.mock import Mock, patch

import requests
from django.db import IntegrityError, transaction
from django.test import override_settings
from rest_framework.test import APITestCase, APIClient

from orders.models import Order
from payments.models import WebhookEvent


class PaymentWebhookTests(APITestCase):
    fixtures = ["orders"]

    def setUp(self):
        self.url = "/api/webhooks/payment/"
        self.payload = {
            "event_id": "evt_test_1",
            "event": "payment.success",
            "order_id": 1,
            "amount": "1500.00",
        }

    def test_success_records_event_and_marks_order_paid(self):
        response = self.client.post(self.url, self.payload, format="json")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"received": True})
        self.assertEqual(Order.objects.get(pk=1).status, Order.Status.PAID)
        event = WebhookEvent.objects.get(event_id="evt_test_1")
        self.assertEqual(event.event_type, "payment.success")
        self.assertEqual(event.order_id, 1)
        self.assertEqual(str(event.amount), "1500.00")

    def test_repeated_event_returns_exact_duplicate_body(self):
        self.client.post(self.url, self.payload, format="json")

        response = self.client.post(self.url, self.payload, format="json")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(), {"received": True, "duplicate": True}
        )
        self.assertEqual(WebhookEvent.objects.count(), 1)
        self.assertEqual(Order.objects.get(pk=1).status, Order.Status.PAID)

    def test_only_success_events_are_accepted(self):
        payload = {**self.payload, "event": "payment.failed"}

        response = self.client.post(self.url, payload, format="json")

        self.assertEqual(response.status_code, 400)
        self.assertEqual(set(response.json()), {"event"})
        self.assertEqual(WebhookEvent.objects.count(), 0)
        self.assertEqual(Order.objects.get(pk=1).status, Order.Status.PENDING)

    def test_invalid_payload_returns_serializer_errors(self):
        response = self.client.post(
            self.url, {"event_id": "evt_invalid"}, format="json"
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            set(response.json()), {"event", "order_id", "amount"}
        )
        self.assertEqual(WebhookEvent.objects.count(), 0)

    def test_event_id_over_storage_limit_is_rejected(self):
        payload = {**self.payload, "event_id": "e" * 101}

        response = self.client.post(self.url, payload, format="json")

        self.assertEqual(response.status_code, 400)
        self.assertIn("event_id", response.json())
        self.assertEqual(WebhookEvent.objects.count(), 0)
        self.assertEqual(Order.objects.get(pk=1).status, Order.Status.PENDING)

    def test_missing_order_returns_exact_not_found_body(self):
        payload = {**self.payload, "order_id": 999}

        response = self.client.post(self.url, payload, format="json")

        self.assertEqual(response.status_code, 404)
        self.assertEqual(
            response.json(),
            {"received": False, "error": "order_not_found"},
        )
        self.assertEqual(WebhookEvent.objects.count(), 0)

    def test_wrong_amount_returns_conflict_without_recording_event(self):
        payload = {**self.payload, "amount": "1500.01"}

        response = self.client.post(self.url, payload, format="json")

        self.assertEqual(response.status_code, 409)
        self.assertEqual(
            response.json(),
            {"received": False, "error": "amount_mismatch"},
        )
        self.assertEqual(WebhookEvent.objects.count(), 0)
        self.assertEqual(Order.objects.get(pk=1).status, Order.Status.PENDING)

    def test_non_pending_order_is_rejected_without_recording_event(self):
        Order.objects.filter(pk=1).update(status=Order.Status.FAILED)

        response = self.client.post(self.url, self.payload, format="json")

        self.assertEqual(response.status_code, 409)
        self.assertEqual(
            response.json(),
            {"received": False, "error": "order_not_pending"},
        )
        self.assertEqual(WebhookEvent.objects.count(), 0)
        self.assertEqual(Order.objects.get(pk=1).status, Order.Status.FAILED)

    def test_reused_event_id_with_different_payload_is_conflict(self):
        self.client.post(self.url, self.payload, format="json")
        payload = {**self.payload, "amount": "1499.00"}

        response = self.client.post(self.url, payload, format="json")

        self.assertEqual(response.status_code, 409)
        self.assertEqual(
            response.json(),
            {"received": False, "error": "event_id_conflict"},
        )
        self.assertEqual(WebhookEvent.objects.count(), 1)
        self.assertEqual(Order.objects.get(pk=1).status, Order.Status.PAID)

    @override_settings(PAYBUDDY_WEBHOOK_SECRET="test-secret")
    def test_missing_or_wrong_secret_is_forbidden(self):
        missing = self.client.post(self.url, self.payload, format="json")
        wrong = self.client.post(
            self.url,
            self.payload,
            format="json",
            HTTP_X_WEBHOOK_SECRET="wrong-secret",
        )

        for response in (missing, wrong):
            self.assertEqual(response.status_code, 403)
            self.assertEqual(
                response.json(),
                {"received": False, "error": "invalid_webhook_secret"},
            )
        self.assertEqual(WebhookEvent.objects.count(), 0)

    @override_settings(PAYBUDDY_WEBHOOK_SECRET="test-secret")
    def test_correct_secret_allows_webhook(self):
        response = self.client.post(
            self.url,
            self.payload,
            format="json",
            HTTP_X_WEBHOOK_SECRET="test-secret",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"received": True})

    def test_unique_conflict_returns_duplicate_when_payload_matches(self):
        WebhookEvent.objects.create(
            event_id=self.payload["event_id"],
            event_type=self.payload["event"],
            order_id=self.payload["order_id"],
            amount=self.payload["amount"],
        )
        matching_query = WebhookEvent.objects.filter(
            event_id=self.payload["event_id"]
        )

        with patch(
            "payments.services.WebhookEvent.objects.filter",
            side_effect=[WebhookEvent.objects.none(), matching_query],
        ):
            response = self.client.post(self.url, self.payload, format="json")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(), {"received": True, "duplicate": True}
        )
        self.assertEqual(WebhookEvent.objects.count(), 1)
        self.assertEqual(Order.objects.get(pk=1).status, Order.Status.PENDING)

    def test_database_enforces_unique_event_id(self):
        WebhookEvent.objects.create(
            event_id=self.payload["event_id"],
            event_type=self.payload["event"],
            order_id=self.payload["order_id"],
            amount=self.payload["amount"],
        )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                WebhookEvent.objects.create(
                    event_id=self.payload["event_id"],
                    event_type=self.payload["event"],
                    order_id=self.payload["order_id"],
                    amount=self.payload["amount"],
                )

    def test_order_state_race_rolls_back_new_event(self):
        with patch("payments.services.Order.objects.filter") as order_filter:
            order_filter.return_value.update.return_value = 0

            response = self.client.post(self.url, self.payload, format="json")

        self.assertEqual(response.status_code, 409)
        self.assertEqual(
            response.json(),
            {"received": False, "error": "order_not_pending"},
        )
        self.assertEqual(WebhookEvent.objects.count(), 0)
        self.assertEqual(Order.objects.get(pk=1).status, Order.Status.PENDING)


class StartPaymentTests(APITestCase):
    fixtures = ["orders"]

    @override_settings(
        PAYBUDDY_API_URL="http://paybuddy.test",
        SHOP_CALLBACK_URL="http://shop.test/api/webhooks/payment/",
    )
    @patch("payments.services.requests.post")
    def test_registers_payment_and_returns_required_fields(self, post):
        post.return_value = Mock(
            status_code=201,
            json=lambda: {
                "payment_id": "pay_123",
                "checkout_url": "http://paybuddy.test/pay/pay_123",
            },
        )

        response = self.client.post("/api/payments/1/start/")

        self.assertEqual(response.status_code, 201)
        self.assertEqual(
            response.json(),
            {
                "order_id": 1,
                "payment_id": "pay_123",
                "checkout_url": "http://paybuddy.test/pay/pay_123",
            },
        )
        post.assert_called_once_with(
            "http://paybuddy.test/payments",
            json={
                "order_id": 1,
                "amount": "1500.00",
                "callback_url": "http://shop.test/api/webhooks/payment/",
            },
            timeout=5,
        )

    @patch("payments.services.requests.post")
    def test_missing_order_returns_exact_error(self, post):
        response = self.client.post("/api/payments/999/start/")

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json(), {"error": "order_not_found"})
        post.assert_not_called()

    @patch("payments.services.requests.post")
    def test_non_pending_order_returns_exact_error(self, post):
        Order.objects.filter(pk=1).update(status=Order.Status.PAID)

        response = self.client.post("/api/payments/1/start/")

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json(), {"error": "order_not_pending"})
        post.assert_not_called()

    @patch(
        "payments.services.requests.post",
        side_effect=requests.ConnectionError("offline"),
    )
    def test_provider_failure_returns_exact_error(self, post):
        response = self.client.post("/api/payments/1/start/")

        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.json(), {"error": "paybuddy_unavailable"})

    @patch("payments.services.requests.post")
    def test_malformed_provider_response_returns_unavailable(self, post):
        post.return_value = Mock(
            status_code=201,
            json=lambda: {"payment_id": "pay_without_checkout"},
        )

        response = self.client.post("/api/payments/1/start/")

        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.json(), {"error": "paybuddy_unavailable"})
