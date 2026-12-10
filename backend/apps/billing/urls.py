from django.urls import path
from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter()
router.register("invoices", views.PlatformInvoiceViewSet, basename="platform-invoice")
router.register("withdrawals", views.PlatformWithdrawalViewSet, basename="platform-withdrawal")

platform_urlpatterns = router.urls
company_urlpatterns = [
    path("subscription/", views.CompanySubscriptionView.as_view(), name="company-subscription"),
    path("subscription/checkout/", views.CompanyCheckoutView.as_view(), name="company-checkout"),
]
