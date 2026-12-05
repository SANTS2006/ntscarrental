from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("services", views.ServiceViewSet, basename="service")
router.register("event-requests", views.RequestViewSet, basename="event-request")
router.register("catalogue-links", views.LinkViewSet, basename="catalogue-link")
urlpatterns = router.urls

public_urlpatterns = [
    path("tenants/<slug:slug>/services/", views.PublicServicesView.as_view(), name="public-services"),
    path("tenants/<slug:slug>/enquiries/", views.PublicEnquiryView.as_view(), name="public-enquiry"),
    path("catalogue/<str:token>/", views.CatalogueView.as_view(), name="public-catalogue"),
    path("catalogue/<str:token>/enquiries/", views.CatalogueEnquiryView.as_view(), name="public-catalogue-enquiry"),
]
