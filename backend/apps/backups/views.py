"""Platform backup console. Requires a platform administrator who has been explicitly granted backup access."""
from django.conf import settings
from rest_framework import serializers, status
from rest_framework.exceptions import ValidationError
from rest_framework.generics import get_object_or_404
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.audit import services as audit
from apps.core.permissions import PasswordChangeNotRequired

from . import adapters, services, tasks
from .models import Backup, Restore

URL_TTL = 120


class HasBackupAccess(BasePermission):
    message = "Backup access has not been granted to your account."

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.is_platform_admin and user.can_manage_backups)


PERMS = [IsAuthenticated, PasswordChangeNotRequired, HasBackupAccess]


class _Sensitive(APIView):
    permission_classes = PERMS
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "sensitive"

    def confirm_password(self, request):
        if not request.user.check_password(str(request.data.get("password", ""))):
            audit.record("backup.reauthentication_failed", request=request, resource_type="Backup")
            raise ValidationError({"password": "Your password is incorrect."})


class BackupSerializer(serializers.ModelSerializer):
    class Meta:
        model = Backup
        fields = ["id", "kind", "status", "database_engine", "size_bytes", "sha256", "key_fingerprint", "created_at",
                  "finished_at", "verified_at", "error"]


class RestoreSerializer(serializers.ModelSerializer):
    class Meta:
        model = Restore
        fields = ["id", "backup", "status", "target_label", "safety_backup", "created_at", "finished_at", "error"]


def _failed(exc):
    return Response({"error": {"code": "backup_error", "message": str(exc), "details": None}},
                    status=status.HTTP_409_CONFLICT)


class BackupListView(APIView):
    permission_classes = PERMS

    def get(self, request):
        return Response({
            "problems": services.readiness(), "retention_days": settings.BACKUP_RETENTION_DAYS,
            "schedule_hours": settings.BACKUP_INTERVAL_HOURS, "restore_target_configured": bool(settings.RESTORE_DATABASE_URL),
            "backups": BackupSerializer(Backup.objects.all()[:100], many=True).data,
            "restores": RestoreSerializer(Restore.objects.all()[:30], many=True).data,
        })

    def post(self, request):
        try:
            backup = services.start(kind=Backup.Kind.MANUAL, user=request.user)
        except adapters.BackupError as exc:
            return _failed(exc)
        audit.record("backup.requested", request=request, resource=backup)
        tasks.run_backup.delay(str(backup.pk))
        backup.refresh_from_db()
        return Response(BackupSerializer(backup).data, status=status.HTTP_202_ACCEPTED)


class VerifyView(APIView):
    permission_classes = PERMS

    def post(self, request, backup_id):
        backup = get_object_or_404(Backup, pk=backup_id)
        try:
            return Response(BackupSerializer(services.reverify(backup, user=request.user)).data)
        except adapters.BackupError as exc:
            return _failed(exc)


class DownloadView(_Sensitive):
    """A two-minute link to the ENCRYPTED file; it is useless without the encryption key."""

    def post(self, request, backup_id):
        self.confirm_password(request)
        backup = get_object_or_404(Backup, pk=backup_id, status=Backup.Status.VERIFIED)
        try:
            url = adapters.get_storage().url(backup.storage_key, URL_TTL)
        except adapters.BackupError as exc:
            return _failed(exc)
        audit.record("backup.downloaded", request=request, resource=backup)
        return Response({"url": url, "expires_in": URL_TTL})


class RestoreView(_Sensitive):
    """Restore into the separate database named by RESTORE_DATABASE_URL (never the live one)."""

    def post(self, request, backup_id):
        self.confirm_password(request)
        backup = get_object_or_404(Backup, pk=backup_id)
        phrase = f"RESTORE {str(backup.pk)[:8]}"
        if request.data.get("confirmation") != phrase:
            raise ValidationError({"confirmation": f"Type exactly: {phrase}"})
        try:
            record = services.restore(backup, target=settings.RESTORE_DATABASE_URL, user=request.user)
        except adapters.BackupError as exc:
            return _failed(exc)
        return Response(RestoreSerializer(record).data, status=status.HTTP_201_CREATED)
