from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import PermissionDenied
from rest_framework.generics import ListAPIView, get_object_or_404
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import CustomerEmailVerified, PasswordChangeNotRequired

from .models import CATEGORIES, Notification, NotificationPreference

BASE = [IsAuthenticated, PasswordChangeNotRequired, CustomerEmailVerified]


def _mine(user):
    return Notification.objects.filter(recipient=user)


class NotificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Notification
        fields = ["id", "category", "title", "body", "link", "read_at", "created_at"]


class NotificationListView(ListAPIView):
    permission_classes = BASE
    serializer_class = NotificationSerializer

    def get_queryset(self):
        qs = _mine(self.request.user)
        return qs.filter(read_at__isnull=True) if self.request.query_params.get("unread") else qs


class UnreadCountView(APIView):
    permission_classes = BASE

    def get(self, request):
        return Response({"unread": _mine(request.user).filter(read_at__isnull=True).count()})


class MarkReadView(APIView):
    permission_classes = BASE

    def post(self, request, pk=None):
        qs = _mine(request.user)
        if pk is not None:
            get_object_or_404(qs, pk=pk)
            qs = qs.filter(pk=pk)
        qs.filter(read_at__isnull=True).update(read_at=timezone.now())
        return Response(status=status.HTTP_204_NO_CONTENT)


class PreferenceInput(serializers.Serializer):
    category = serializers.ChoiceField(choices=CATEGORIES)
    in_app = serializers.BooleanField()
    email = serializers.BooleanField()


class PreferencesView(APIView):
    permission_classes = BASE

    def _payload(self, user):
        saved = {p.category: p for p in NotificationPreference.objects.filter(user=user)}
        return [{"category": key, "label": label, "in_app": saved[key].in_app if key in saved else True,
                 "email": saved[key].email if key in saved else False} for key, label in CATEGORIES]

    def get(self, request):
        return Response(self._payload(request.user))

    def put(self, request):
        if request.user.tenant is None:
            raise PermissionDenied("Platform accounts have no notification preferences.")
        data = PreferenceInput(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        NotificationPreference.objects.update_or_create(
            user=request.user, category=v["category"],
            defaults={"tenant": request.user.tenant, "in_app": v["in_app"], "email": v["email"]})
        return Response(self._payload(request.user))
