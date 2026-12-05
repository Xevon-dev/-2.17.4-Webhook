import requests
from django.conf import settings
from django.db import IntegrityError, transaction

from orders.models import Order
from payments.models import WebhookEvent


class OrderNotFound(Exception):
    """Raised when a payment refers to an order that does not exist."""


class OrderNotPending(Exception):
    """Raised when a payment cannot be applied to an order's current state."""


class AmountMismatch(Exception):
    """Raised when a webhook amount does not match the stored order amount."""


class WebhookEventConflict(Exception):
    """Raised when an event ID is reused with different event data."""


class PayBuddyUnavailable(Exception):
    """Raised when PayBuddy cannot register a payment."""


def _event_matches(existing, *, event_type, order_id, amount):
    return (
        existing.event_type == event_type
        and existing.order_id == order_id
        and existing.amount == amount
    )


@transaction.atomic
def process_payment_event(*, event_id, event_type, order_id, amount):
    existing = WebhookEvent.objects.filter(event_id=event_id).first()
    if existing is not None:
        if not _event_matches(
            existing, event_type=event_type, order_id=order_id, amount=amount
        ):
            raise WebhookEventConflict
        return False

    try:
        order = Order.objects.get(pk=order_id)
    except Order.DoesNotExist as exc:
        raise OrderNotFound from exc

    if order.amount != amount:
        raise AmountMismatch
    if order.status != Order.Status.PENDING:
        raise OrderNotPending

    try:
        with transaction.atomic():
            WebhookEvent.objects.create(
                event_id=event_id,
                event_type=event_type,
                order=order,
                amount=amount,
            )
    except IntegrityError:
        existing = WebhookEvent.objects.filter(event_id=event_id).first()
        if existing is None:
            raise
        if not _event_matches(
            existing, event_type=event_type, order_id=order_id, amount=amount
        ):
            raise WebhookEventConflict
        return False

    updated = Order.objects.filter(
        pk=order_id, status=Order.Status.PENDING
    ).update(status=Order.Status.PAID)
    if updated == 0:
        raise OrderNotPending
    return True


def register_payment(order_id):
    try:
        order = Order.objects.get(pk=order_id)
    except Order.DoesNotExist as exc:
        raise OrderNotFound from exc

    if order.status != Order.Status.PENDING:
        raise OrderNotPending

    try:
        response = requests.post(
            f"{settings.PAYBUDDY_API_URL.rstrip('/')}/payments",
            json={
                "order_id": order.pk,
                "amount": str(order.amount),
                "callback_url": settings.SHOP_CALLBACK_URL,
            },
            timeout=5,
        )
        response.raise_for_status()
        payment = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise PayBuddyUnavailable from exc

    if not isinstance(payment, dict) or not all(
        isinstance(payment.get(key), str) and payment[key]
        for key in ("payment_id", "checkout_url")
    ):
        raise PayBuddyUnavailable

    return {
        "order_id": order.pk,
        "payment_id": payment["payment_id"],
        "checkout_url": payment["checkout_url"],
    }
