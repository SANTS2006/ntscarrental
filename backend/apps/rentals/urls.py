from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views
from .deposit_views import urlpatterns as deposit_urlpatterns

router = DefaultRouter()
router.register("rental-agreements", views.AgreementViewSet, basename="agreement")

urlpatterns = [
    path("rentals/board/", views.RentalBoardView.as_view(), name="rental-board"),
    path("rentals/<uuid:reservation_id>/agreement/", views.IssueAgreementView.as_view(), name="agreement-issue"),
    path("handovers/<uuid:reservation_id>/", views.HandoverView.as_view(), name="handover"),
    path("handovers/<uuid:reservation_id>/pdf/", views.HandoverReport.as_view(), name="handover-pdf"),
    path("returns/<uuid:reservation_id>/", views.ReturnView.as_view(), name="return"),
    path("returns/<uuid:reservation_id>/pdf/", views.ReturnReport.as_view(), name="return-pdf"),
    path("inspections/<uuid:reservation_id>/", views.InspectionView.as_view(), name="inspection"),
    *deposit_urlpatterns,
    *router.urls,
]
