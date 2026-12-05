from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("vehicles", views.VehicleViewSet, basename="vehicle")
router.register("vehicle-categories", views.CategoryViewSet, basename="vehicle-category")

urlpatterns = [
    path("availability/", views.StaffAvailabilityView.as_view(), name="availability"),
    *router.urls,
]

public_urlpatterns = [
    path("tenants/<slug:slug>/categories/", views.PublicCategoryList.as_view(), name="public-categories"),
    path("tenants/<slug:slug>/vehicles/", views.PublicVehicleList.as_view(), name="public-vehicles"),
    path("tenants/<slug:slug>/vehicles/<uuid:pk>/", views.PublicVehicleDetail.as_view(), name="public-vehicle"),
]
