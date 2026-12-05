"""Send a demo PayBuddy webhook directly to the shop's webhook endpoint."""

import argparse
import os
import uuid
from decimal import Decimal

import requests


DEFAULT_WEBHOOK_URL = "http://127.0.0.1:8000/api/webhooks/payment/"


def send_event(
    *,
    webhook_url,
    order_id,
    amount,
    event="payment.success",
    event_id=None,
    secret=None,
    timeout=5,
):
    payload = {
        "event_id": event_id or f"evt_{uuid.uuid4().hex[:12]}",
        "event": event,
        "order_id": order_id,
        "amount": amount,
    }
    headers = {"X-Webhook-Secret": secret} if secret else {}
    return requests.post(
        webhook_url, json=payload, headers=headers, timeout=timeout
    )


def send_scenario(
    *,
    scenario,
    webhook_url=DEFAULT_WEBHOOK_URL,
    order_id=1,
    amount="1500.00",
    event_id=None,
    secret=None,
):
    event_id = event_id or f"evt_{uuid.uuid4().hex[:12]}"
    if scenario == "wrong-amount":
        amount = str(Decimal(amount) + Decimal("0.01"))
    elif scenario == "unknown-order":
        order_id = 999999
    elif scenario not in ("success", "repeat"):
        raise ValueError(f"Unknown scenario: {scenario}")

    responses = [
        send_event(
            webhook_url=webhook_url,
            order_id=order_id,
            amount=amount,
            event_id=event_id,
            secret=secret,
        )
    ]
    if scenario == "repeat":
        responses.append(
            send_event(
                webhook_url=webhook_url,
                order_id=order_id,
                amount=amount,
                event_id=event_id,
                secret=secret,
            )
        )
    return responses


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=DEFAULT_WEBHOOK_URL)
    parser.add_argument("--order-id", type=int, default=1)
    parser.add_argument("--amount", default="1500.00")
    parser.add_argument(
        "--scenario",
        choices=("success", "repeat", "wrong-amount", "unknown-order"),
        default="success",
    )
    parser.add_argument("--event-id", default=None)
    args = parser.parse_args(argv)

    responses = send_scenario(
        scenario=args.scenario,
        webhook_url=args.url,
        order_id=args.order_id,
        amount=args.amount,
        event_id=args.event_id,
        secret=os.environ.get("PAYBUDDY_WEBHOOK_SECRET"),
    )
    for response in responses:
        print(f"{response.status_code}: {response.text}")
    return 0 if all(response.ok for response in responses) else 1


if __name__ == "__main__":
    raise SystemExit(main())
