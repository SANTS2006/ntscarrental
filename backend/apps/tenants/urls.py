from django.urls import path
from rest_framework.routers import DefaultRouter

from . import analytics, global_data, contact, views

router = DefaultRouter()
router.register("tenants", views.TenantViewSet, basename="platform-tenant")
router.register("plans", views.PlanViewSet, basename="platform-plan")

platform_urlpatterns = [
    path("dashboard/", views.PlatformDashboardView.as_view(), name="platform-dashboard"),
    path("data/", global_data.GlobalDataView.as_view(), name="platform-data"),
    path("data/restore/<uuid:deleted_id>/", global_data.GlobalRestoreView.as_view(), name="platform-data-restore"),
    path("data/<str:resource>/<uuid:pk>/", global_data.GlobalRecordView.as_view(), name="platform-data-record"),
    path("admins/", views.PlatformAdminsView.as_view(), name="platform-admins"),
    path("analytics/", analytics.PlatformAnalyticsView.as_view(), name="platform-analytics"),
    path("settings/", views.PlatformSettingsView.as_view(), name="platform-settings"),
    *router.urls,
]

public_urlpatterns = [
    path("platform/", views.PublicPlatformView.as_view(), name="public-platform"),
    path("contact/", contact.PlatformContactView.as_view(), name="public-contact"),
    path("tenants/<slug:slug>/contact/", contact.TenantContactView.as_view(), name="public-tenant-contact"),
    path("tenants/<slug:slug>/manifest.webmanifest", views.tenant_manifest, name="public-tenant-manifest"),
    path("tenants/<slug:slug>/icon-<int:size>.png", views.tenant_icon, name="public-tenant-icon"),
    path("plans/", views.PublicPlansView.as_view(), name="public-plans"),
    path("tenants/<slug:slug>/", views.PublicTenantView.as_view(), name="public-tenant"),
]

inbox_router = DefaultRouter()
inbox_router.register("contact-messages", contact.ContactMessageViewSet, basename="contact-message")
inbox_urlpatterns = inbox_router.urls

company_urlpatterns = [
    path("site/", views.CompanySiteView.as_view(), name="company-site"),
    path("settings/", views.CompanySettingsView.as_view(), name="company-settings"),
    path("logo/", views.CompanyLogoView.as_view(), name="company-logo"),
]
