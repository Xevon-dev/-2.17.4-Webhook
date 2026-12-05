from django.db import models

from orders.models import Order


class WebhookEvent(models.Model):
    event_id = models.CharField(max_length=100, unique=True)
    event_type = models.CharField(max_length=100)
    order = models.ForeignKey(
        Order, on_delete=models.PROTECT, related_name="webhook_events"
    )
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    received_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return (
            f"{self.event_id}: {self.event_type} for order {self.order_id}, "
            f"amount {self.amount}"
        )
