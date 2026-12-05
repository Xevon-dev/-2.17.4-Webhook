from django.contrib import admin

from orders.models import Order


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ("id", "customer_name", "amount", "status", "updated_at")
    list_filter = ("status",)
    readonly_fields = ("created_at", "updated_at")
