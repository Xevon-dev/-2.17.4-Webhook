from django.urls import path

from payments.views import PaymentWebhookView

urlpatterns = [
    path("payment/", PaymentWebhookView.as_view(), name="payment-webhook"),
]
