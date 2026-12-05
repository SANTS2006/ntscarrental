from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("maintenance-types", views.TypeViewSet, basename="maintenance-type")
router.register("maintenance", views.MaintenanceViewSet, basename="maintenance")
router.register("expenses", views.ExpenseViewSet, basename="expense")

urlpatterns = [
    path("maintenance/reminders/", views.ReminderView.as_view(), name="fleet-reminders"),
    path("maintenance/profitability/", views.ProfitabilityView.as_view(), name="fleet-profitability"),
    path("vehicles/<uuid:vehicle_id>/documents/", views.VehicleDocumentView.as_view(), name="vehicle-documents"),
    path("fleet-documents/<uuid:document_id>/url/", views.DocumentUrlView.as_view(), name="fleet-document-url"),
    *router.urls,
]
