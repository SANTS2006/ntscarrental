"""Feedback about a website, given by anyone who visits it (no account needed).

Platform website feedback goes to the platform administrator. Feedback about a company's website goes to that
company's administrators and is also visible to the platform administrator.
"""
from django.db import transaction
from django.utils import timezone
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.generics import get_object_or_404
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.accounts.models import Role, User
from apps.accounts.roles import holding
from apps.audit import services as audit
from apps.core.email import send_templated
from apps.core.permissions import PasswordChangeNotRequired
from apps.notifications.services import deliver
from apps.tenants.contact import IsWebsiteOwner
from apps.tenants.models import PlatformSettings, Tenant

from .models import SiteFeedback


class FeedbackInput(serializers.Serializer):
    name = serializers.CharField(max_length=150, required=False, allow_blank=True, default="")
    email = serializers.EmailField(required=False, allow_blank=True, default="")
    rating = serializers.IntegerField(min_value=1, max_value=5)
    message = serializers.CharField(max_length=2000, min_length=5)
    company_website = serializers.CharField(required=False, allow_blank=True, default="")  # bot trap


def _announce(item: SiteFeedback) -> None:
    """Tell the owner. The text itself is never copied into emails or notifications."""
    tenant = item.tenant
    to = tenant.contact_email if tenant else PlatformSettings.load().contact_email
    if to:
        send_templated(to=to, tenant=tenant, subject="New feedback about your website", heading="New feedback received",
                       paragraphs=["A visitor left feedback about your website. Sign in to read it."],
                       dedupe_key=f"feedback:{item.pk}", link="/company/feedback" if tenant else "/platform/feedback",
                       link_label="Read the feedback")
    if tenant:
        for admin in User.objects.filter(holding(Role.COMPANY_ADMIN), tenant=tenant, is_active=True).distinct():
            deliver(admin, category="customers", title="New feedback about your website",
                    link="/company/feedback", dedupe_key=f"feedback:{item.pk}")


class _PublicFeedback(APIView):
    permission_classes = [AllowAny]
    authentication_classes: list = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "feedback"

    def receive(self, request, tenant):
        data = FeedbackInput(data=request.data)
        data.is_valid(raise_exception=True)
        values = dict(data.validated_data)
        if not values.pop("company_website"):
            with transaction.atomic():
                item = SiteFeedback.objects.create(tenant=tenant, **values)
                audit.record("feedback.received", request=request, tenant=tenant, resource=item)
            _announce(item)
        return Response({"detail": "Thank you. Your feedback has been sent."}, status=status.HTTP_201_CREATED)


class PlatformFeedbackView(_PublicFeedback):
    def post(self, request):
        return self.receive(request, None)


class TenantFeedbackView(_PublicFeedback):
    def post(self, request, slug):
        return self.receive(request, get_object_or_404(Tenant, slug=slug, status__in=Tenant.LIVE_STATUSES))


class SiteFeedbackSerializer(serializers.ModelSerializer):
    website = serializers.SerializerMethodField()

    def get_website(self, obj):
        return obj.tenant.name if obj.tenant_id else "Main website"

    class Meta:
        model = SiteFeedback
        fields = ["id", "website", "name", "email", "rating", "message", "read_at", "created_at"]
        read_only_fields = fields


class SiteFeedbackViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """The platform administrator reads the main website's feedback and every company's; a company administrator
    reads only their own company's."""

    serializer_class = SiteFeedbackSerializer
    permission_classes = [IsAuthenticated, PasswordChangeNotRequired, IsWebsiteOwner]

    def get_queryset(self):
        user = self.request.user
        rows = SiteFeedback.objects.select_related("tenant")
        if not user.is_platform_admin:
            rows = rows.filter(tenant=user.tenant)
        elif self.request.query_params.get("site") == "platform":
            rows = rows.filter(tenant__isnull=True)
        elif self.request.query_params.get("site") == "companies":
            rows = rows.filter(tenant__isnull=False)
        if self.request.query_params.get("unread") == "true":
            rows = rows.filter(read_at__isnull=True)
        return rows

    def _mark(self, when):
        item = self.get_object()
        item.read_at = when
        item.save(update_fields=["read_at", "updated_at"])
        return Response(SiteFeedbackSerializer(item).data)

    @action(detail=True, methods=["post"])
    def read(self, request, pk=None):
        return self._mark(timezone.now())

    @action(detail=True, methods=["post"])
    def unread(self, request, pk=None):
        return self._mark(None)
