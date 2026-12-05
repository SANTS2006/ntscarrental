from django.urls import path

from . import views

urlpatterns = [
    path("", views.BackupListView.as_view(), name="backups"),
    path("<uuid:backup_id>/verify/", views.VerifyView.as_view(), name="backup-verify"),
    path("<uuid:backup_id>/download/", views.DownloadView.as_view(), name="backup-download"),
    path("<uuid:backup_id>/restore/", views.RestoreView.as_view(), name="backup-restore"),
]
