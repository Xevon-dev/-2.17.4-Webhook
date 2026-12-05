from django.urls import path

from payments.views import StartPaymentView

urlpatterns = [
    path("<int:order_id>/start/", StartPaymentView.as_view(), name="start-payment"),
]
