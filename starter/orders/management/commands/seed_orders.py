from django.core.management.base import BaseCommand
from django.db import transaction

from orders.models import Order
from payments.models import WebhookEvent


class Command(BaseCommand):
    help = "Reset the demo orders and clear received payment events."

    @transaction.atomic
    def handle(self, *args, **options):
        WebhookEvent.objects.all().delete()
        orders = (
            (1, "Alice", "1500.00"),
            (2, "Bob", "750.00"),
            (3, "Charlie", "2300.00"),
        )
        for order_id, customer_name, amount in orders:
            Order.objects.update_or_create(
                pk=order_id,
                defaults={
                    "customer_name": customer_name,
                    "amount": amount,
                    "status": Order.Status.PENDING,
                },
            )
        self.stdout.write(self.style.SUCCESS("Seeded orders 1-3 as PENDING."))
