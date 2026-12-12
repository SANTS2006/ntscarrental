from django.conf import settings
from django.contrib import admin
from django.urls import include, path, re_path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from apps.accounts import gate_views
from apps.billing import urls as billing
from apps.monitoring import urls as monitoring
from apps.core import checks, health, web  # noqa: F401  (importing checks registers the deploy checks)
from apps.feedback.urls import public_urlpatterns as feedback_public_urlpatterns
from apps.tenants.urls import company_urlpatterns, inbox_urlpatterns, platform_urlpatterns, public_urlpatterns
from apps.tenants.views import sitemap_xml
from apps.fleet.urls import public_urlpatterns as fleet_public_urlpatterns
from apps.reservations.urls import public_urlpatterns as reservation_public_urlpatterns
from apps.offerings.urls import public_urlpatterns as offering_public_urlpatterns

api_v1 = [
    path("gate/open/", gate_views.OpenGateView.as_view(), name="gate-open"),
    path("auth/", include("apps.accounts.urls")),
    path("branches/", include("apps.branches.urls")),
    path("staff/", include("apps.staff.urls")),
    path("customers/", include("apps.customers.urls")),
    path("", include("apps.fleet.urls")),
    path("", include("apps.reservations.urls")),
    path("", include("apps.payments.urls")),
    path("", include("apps.rentals.urls")),
    path("", include("apps.maintenance.urls")),
    path("", include("apps.reports.urls")),
    path("", include("apps.offerings.urls")),
    path("", include("apps.audit.urls")),
    path("", include("apps.feedback.urls")),
    path("", include(inbox_urlpatterns)),
    path("payroll/", include("apps.payroll.urls")),
    path("backups/", include("apps.backups.urls")),
    path("notifications/", include("apps.notifications.urls")),
    path("platform/", include((platform_urlpatterns + billing.platform_urlpatterns + monitoring.platform_urlpatterns,
                               "platform"))),
    path("company/", include((company_urlpatterns + billing.company_urlpatterns, "company"))),
    path("public/", include((public_urlpatterns + fleet_public_urlpatterns + reservation_public_urlpatterns + offering_public_urlpatterns + feedback_public_urlpatterns, "public"))),
]

urlpatterns = [
    path("sitemap.xml", sitemap_xml),
    path("robots.txt", web.robots_txt),
    path("api/v1/health/", health.live),
    path("api/v1/health/ready/", health.ready),
    path("api/v1/", include(api_v1)),
]

# Off unless asked for: Django's admin sign-in bypasses the lockout and first-login password rules of the API.
if settings.ENABLE_DJANGO_ADMIN:
    urlpatterns.append(path("admin/", admin.site.urls))
if settings.ENABLE_API_DOCS:
    urlpatterns += [
        path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
        path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="docs"),
    ]

# Last: every other address is a page of the website.
urlpatterns.append(re_path(r"^(?!api/|ws/|static/|assets/|admin/)(?P<path>.*)$", web.page))
