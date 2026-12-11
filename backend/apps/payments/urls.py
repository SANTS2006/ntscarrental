from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("receipts", views.ReceiptViewSet, basename="receipt")
router.register("refunds", views.RefundViewSet, basename="refund")
router.register("withdrawals", views.WithdrawalViewSet, basename="withdrawal")
router.register("payments", views.PaymentViewSet, basename="payment")

urlpatterns = [
    path("payments/initiate/", views.InitiatePaymentView.as_view(), name="payment-initiate"),
    path("payments/record/", views.RecordPaymentView.as_view(), name="payment-record"),
    path("payments/webhooks/monime/", views.MonimeWebhookView.as_view(), name="monime-webhook"),
    path("payments/webhooks/monime/<slug:slug>/", views.MonimeWebhookView.as_view(), name="monime-webhook-tenant"),
    path("monime/settings/", views.CompanyMonimeView.as_view(), name="company-monime"),
    path("monime/tenants/<uuid:tenant_id>/", views.PlatformTenantMonimeView.as_view(), name="platform-tenant-monime"),
    *router.urls,
]
