from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("reservations", views.ReservationViewSet, basename="reservation")
router.register("extras", views.ExtraViewSet, basename="extra")
router.register("pricing-rules", views.PricingRuleViewSet, basename="pricing-rule")

urlpatterns = [path("quotations/", views.StaffQuoteView.as_view(), name="staff-quote"), *router.urls]

public_urlpatterns = [
    path("tenants/<slug:slug>/quote/", views.PublicQuoteView.as_view(), name="public-quote"),
    path("tenants/<slug:slug>/branches/", views.PublicBranchesView.as_view(), name="public-branches"),
    path("tenants/<slug:slug>/extras/", views.PublicExtrasView.as_view(), name="public-extras"),
]
