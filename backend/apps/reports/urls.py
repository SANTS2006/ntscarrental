from django.urls import path

from . import views

urlpatterns = [
    path("dashboard/", views.DashboardView.as_view(), name="dashboard"),
    path("reports/", views.ReportCatalogueView.as_view(), name="report-catalogue"),
    path("reports/<slug:key>/", views.ReportView.as_view(), name="report"),
    path("report-schedules/", views.ReportScheduleListView.as_view(), name="report-schedules"),
    path("report-schedules/<uuid:schedule_id>/", views.ReportScheduleDetailView.as_view(), name="report-schedule"),
    path("shifts/", views.ShiftListView.as_view(), name="shift-list"),
    path("shifts/<uuid:shift_id>/", views.ShiftDetailView.as_view(), name="shift-detail"),
    path("shifts/<uuid:shift_id>/close/", views.ShiftCloseView.as_view(), name="shift-close"),
    path("shifts/<uuid:shift_id>/entries/", views.ShiftEntryView.as_view(), name="shift-entries"),
]
