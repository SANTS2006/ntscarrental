from django.urls import path

from . import views

platform_urlpatterns = [
    path("monitoring/", views.MonitoringView.as_view(), name="platform-monitoring"),
    path("monitoring/errors/<int:pk>/resolve/", views.ResolveErrorView.as_view(), name="platform-error-resolve"),
]
