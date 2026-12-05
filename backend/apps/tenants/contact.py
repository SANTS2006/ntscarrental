"""Website contact forms.

A message sent from the main website belongs to the platform (no company); one sent from a company's website
belongs to that company. Each administrator sees only their own website's messages.
"""
from django.db import transaction
from django.utils import timezone
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.generics import get_object_or_404
from rest_framework.permissions import AllowAny, BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.accounts.models import Role, User
from apps.audit import services as audit
from apps.core.email import send_templated
from apps.core.permissions import PasswordChangeNotRequired
from apps.accounts.roles import holding
from apps.notifications.services import deliver

from .models import ContactMessage, PlatformSettings, Tenant


class ContactInput(serializers.Serializer):
    name = serializers.CharField(max_length=150, min_length=2)
    email = serializers.EmailField()
    phone = serializers.CharField(max_length=30, required=False, allow_blank=True, default="")
    subject = serializers.CharField(max_length=150, min_length=2)
    message = serializers.CharField(max_length=3000, min_length=10)
    # A field people never see. Programs that fill in every box give themselves away.
    company_website = serializers.CharField(required=False, allow_blank=True, default="")


def _announce(message: ContactMessage) -> None:
    """Tell the owner a message is waiting. The text itself is never copied into emails."""
    tenant = message.tenant
    to = tenant.contact_email if tenant else PlatformSettings.load().contact_email
    if to:
        send_templated(to=to, tenant=tenant, subject="New message from your website",
                       heading="A new message is waiting",
                       paragraphs=["Someone used the contact form on your website. Sign in to read it."],
                       dedupe_key=f"contact:{message.pk}",
                       link="/company/messages" if tenant else "/platform/messages", link_label="Read the message")
    if tenant:  # in-app notifications are company records, so the platform administrator has none
        for admin in User.objects.filter(holding(Role.COMPANY_ADMIN), tenant=tenant, is_active=True).distinct():
            deliver(admin, category="customers", title="New message from your website",
                    link="/company/messages", dedupe_key=f"contact:{message.pk}")


class _PublicContact(APIView):
    permission_classes = [AllowAny]
    authentication_classes: list = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "contact"

    def receive(self, request, tenant):
        data = ContactInput(data=request.data)
        data.is_valid(raise_exception=True)
        values = dict(data.validated_data)
        if not values.pop("company_website"):
            with transaction.atomic():
                message = ContactMessage.objects.create(tenant=tenant, **values)
                audit.record("contact.received", request=request, tenant=tenant, resource=message)
            _announce(message)
        return Response({"detail": "Your message has been sent."}, status=status.HTTP_201_CREATED)


class PlatformContactView(_PublicContact):
    def post(self, request):
        return self.receive(request, None)


class TenantContactView(_PublicContact):
    def post(self, request, slug):
        return self.receive(request, get_object_or_404(Tenant, slug=slug, status__in=Tenant.LIVE_STATUSES))


class IsWebsiteOwner(BasePermission):
    def has_permission(self, request, view):
        user = request.user
        if not (user and user.is_authenticated):
            return False
        return user.is_platform_admin or (user.role == Role.COMPANY_ADMIN and user.tenant_id is not None)


class ContactMessageSerializer(serializers.ModelSerializer):
    class Meta:
        model = ContactMessage
        fields = ["id", "name", "email", "phone", "subject", "message", "read_at", "created_at"]
        read_only_fields = fields


class ContactMessageViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    serializer_class = ContactMessageSerializer
    permission_classes = [IsAuthenticated, PasswordChangeNotRequired, IsWebsiteOwner]

    def get_queryset(self):
        # tenant=None selects only the main website's messages: the platform never reads a company's inbox here
        rows = ContactMessage.objects.filter(tenant=self.request.user.tenant)
        if self.request.query_params.get("unread") == "true":
            rows = rows.filter(read_at__isnull=True)
        return rows

    def _mark(self, when):
        message = self.get_object()
        message.read_at = when
        message.save(update_fields=["read_at", "updated_at"])
        return Response(ContactMessageSerializer(message).data)

    @action(detail=True, methods=["post"])
    def read(self, request, pk=None):
        return self._mark(timezone.now())

    @action(detail=True, methods=["post"])
    def unread(self, request, pk=None):
        return self._mark(None)
