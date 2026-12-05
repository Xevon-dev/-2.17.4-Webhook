from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/webhooks/", include("payments.urls")),
    path("api/payments/", include("payments.checkout_urls")),
]
