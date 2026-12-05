from django.urls import path

from . import views

urlpatterns = [
    path("", views.NotificationListView.as_view(), name="notifications"),
    path("unread-count/", views.UnreadCountView.as_view(), name="notifications-unread"),
    path("read-all/", views.MarkReadView.as_view(), name="notifications-read-all"),
    path("preferences/", views.PreferencesView.as_view(), name="notification-preferences"),
    path("<uuid:pk>/read/", views.MarkReadView.as_view(), name="notification-read"),
]
