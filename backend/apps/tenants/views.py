from datetime import timedelta

from django.db.models import Count, Prefetch, Q, Sum
from django.db.models.functions import TruncMonth
from django.utils import timezone
from rest_framework.throttling import UserRateThrottle
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.generics import ListAPIView, RetrieveAPIView
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core import storage
from apps.core.middleware import MAINTENANCE_CACHE_KEY
from apps.core.throttling import SensitiveWriteThrottle
from apps.accounts.models import Role, User
from apps.accounts.roles import holding
from apps.audit import services as audit
from apps.audit.models import AuditLog
from apps.billing.models import SubscriptionInvoice
from apps.core.permissions import (CustomerEmailVerified, HasRole, IsPlatformAdmin, PasswordChangeNotRequired,
                                   has_platform_perm)

from . import lifecycle, services
from .models import PlanPriceHistory, PlatformSettings, SubscriptionPlan, Tenant, TenantSettings, TenantSite
from .serializers import (CompanyBrandingSerializer, PlatformSettingsSerializer, PublicPlanSerializer,
                          PublicPlatformSerializer, PublicTenantSerializer, SubscriptionPlanSerializer,
                          TenantRegistrationSerializer, TenantSerializer, TenantSettingsSerializer,
                          TenantSiteSerializer)

PLATFORM_ONLY = [IsAuthenticated, PasswordChangeNotRequired, IsPlatformAdmin]


class TenantViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.UpdateModelMixin,
                    viewsets.GenericViewSet):
    """Platform administrator: register, edit, suspend and reactivate rental companies."""
    throttle_classes = [UserRateThrottle, SensitiveWriteThrottle]

    permission_classes = PLATFORM_ONLY
    serializer_class = TenantSerializer
    filterset_fields = ["status", "country", "plan"]
    http_method_names = ["get", "post", "patch", "head", "options"]

    def get_queryset(self):
        admins = User.objects.filter(holding(Role.COMPANY_ADMIN)).distinct().order_by("created_at")
        qs = Tenant.objects.select_related("plan").prefetch_related(Prefetch("users", admins, to_attr="admins"))
        term = self.request.query_params.get("search", "").strip()[:100]
        if term and self.action == "list":  # company name, address or an administrator's email, never a customer's
            qs = qs.filter(Q(name__icontains=term) | Q(slug__icontains=term)
                           | Q(pk__in=admins.filter(email__icontains=term).values("tenant_id")))
        return qs

    def create(self, request):
        serializer = TenantRegistrationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        tenant, admin, temp_password = services.create_tenant_with_admin(
            request=request, data=serializer.validated_data)
        services.send_onboarding_email(tenant, admin, temp_password)  # after commit, never inside the transaction
        tenant = self.get_queryset().get(pk=tenant.pk)
        return Response(TenantSerializer(tenant).data, status=status.HTTP_201_CREATED)

    def perform_update(self, serializer):
        before = dict(TenantSerializer(serializer.instance).data)
        serializer.save()
        audit.record("tenant.updated", request=self.request, tenant=serializer.instance,
                     resource=serializer.instance, before=before, after=dict(serializer.data))

    ACTION_PERMS = {"create": "companies.manage", "partial_update": "companies.manage", "update": "companies.manage",
                    "suspend": "companies.manage", "reactivate": "companies.manage", "remove": "companies.delete",
                    "restore": "companies.delete"}

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        code = self.ACTION_PERMS.get(self.action)
        if code and not has_platform_perm(request.user, code):
            raise PermissionDenied("Your platform role does not allow this.")

    def _status(self, request, status_):
        tenant = lifecycle.change_company_status(request=request, tenant=self.get_object(), status=status_,
                                                 reason=str(request.data.get("reason", "")))
        return Response(TenantSerializer(self.get_queryset().get(pk=tenant.pk)).data)

    @action(detail=True, methods=["post"])
    def suspend(self, request, pk=None):
        return self._status(request, Tenant.Status.SUSPENDED)

    @action(detail=True, methods=["post"])
    def reactivate(self, request, pk=None):
        return self._status(request, Tenant.Status.ACTIVE)

    @action(detail=True, methods=["post"], url_path="delete")
    def remove(self, request, pk=None):
        return self._status(request, Tenant.Status.DELETED)

    @action(detail=True, methods=["post"])
    def restore(self, request, pk=None):
        return self._status(request, "restore")

    @action(detail=True, methods=["get"])
    def history(self, request, pk=None):
        rows = self.get_object().status_history.select_related("changed_by")
        return Response([{"from": h.previous_status, "to": h.new_status, "reason": h.reason, "at": h.created_at,
                          "by": h.changed_by.full_name if h.changed_by else ""} for h in rows])


class PlanViewSet(viewsets.ModelViewSet):
    """Plans: pricing is tracked, archiving replaces deleting, and a used plan is never destroyed."""
    throttle_classes = [UserRateThrottle, SensitiveWriteThrottle]
    permission_classes = PLATFORM_ONLY
    serializer_class = SubscriptionPlanSerializer
    queryset = SubscriptionPlan.objects.all()
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    ACTION_PERMS = {"create": "plans.manage", "archive": "plans.manage", "restore": "plans.manage",
                    "destroy": "plans.pricing", "migrate": "plans.pricing"}

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        code = self.ACTION_PERMS.get(self.action)
        if code and not has_platform_perm(request.user, code):
            raise PermissionDenied("Your platform role does not allow this.")

    def perform_create(self, serializer):
        serializer.save()
        audit.record("plan.created", request=self.request, resource=serializer.instance)

    def update(self, request, *args, **kwargs):
        plan = self.get_object()
        serializer = self.get_serializer(plan, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        new = serializer.validated_data
        before = {k: getattr(plan, k) for k in lifecycle.PRICE_FIELDS}
        priced = any(k in new and new[k] != before[k] for k in lifecycle.PRICE_FIELDS)
        if priced and not has_platform_perm(request.user, "plans.pricing"):
            raise PermissionDenied("Your platform role may not change prices.")
        if not priced and not has_platform_perm(request.user, "plans.manage"):
            raise PermissionDenied("Your platform role may not edit plans.")
        if priced:
            reason = str(request.data.get("reason", "")).strip()
            if not reason:
                raise ValidationError({"reason": "Say why the price is changing."})
            count = lifecycle.subscribers(plan)
            if count and request.data.get("confirm_subscribers") is not True:
                return Response({"error": {"code": "confirm_subscribers", "details": {"subscribers": count},
                                           "message": f"{count} companies are on this plan. They keep what they "
                                                      "have paid; the new price applies from their next invoice. "
                                                      "Confirm to continue."}}, status=status.HTTP_409_CONFLICT)
            effective = request.data.get("effective_date") or None
        if plan.archived_at and new.get("is_active"):
            raise ValidationError({"detail": "Restore this plan before switching it on."})
        with transaction.atomic():
            serializer.save()
            if priced:
                lifecycle.record_price_change(request=request, plan=plan, before=before, reason=reason,
                                              effective=effective)
        audit.record("plan.updated", request=request, resource=plan)
        return Response(serializer.data)

    def destroy(self, request, *args, **kwargs):
        lifecycle.delete_plan(request=request, plan=self.get_object())
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=["post"])
    def archive(self, request, pk=None):
        return Response(self.get_serializer(lifecycle.archive(request=request, plan=self.get_object())).data)

    @action(detail=True, methods=["post"])
    def restore(self, request, pk=None):
        return Response(self.get_serializer(lifecycle.restore(request=request, plan=self.get_object())).data)

    @action(detail=True, methods=["get"])
    def details(self, request, pk=None):
        plan = self.get_object()
        history = [{"previous_price": str(h.previous_price), "new_price": str(h.new_price),
                    "previous_currency": h.previous_currency, "new_currency": h.new_currency,
                    "previous_period": h.previous_period, "new_period": h.new_period, "effective_date": h.effective_date,
                    "reason": h.reason, "at": h.created_at, "by": h.changed_by.full_name if h.changed_by else "",
                    "subscribers": h.subscribers_at_change} for h in plan.price_history.select_related("changed_by")]
        return Response({"stats": lifecycle.stats(plan), "usage": lifecycle.usage_counts(plan), "price_history": history})

    @action(detail=True, methods=["post"])
    def migrate(self, request, pk=None):
        old = self.get_object()
        new = get_object_or_404(SubscriptionPlan, pk=request.data.get("to_plan"))
        if request.data.get("confirm") is not True:
            return Response(lifecycle.migration_preview(old, new))
        return Response({"moved": lifecycle.migrate(request=request, old=old, new=new)})


class PlatformSettingsView(APIView):
    throttle_classes = [UserRateThrottle, SensitiveWriteThrottle]
    permission_classes = PLATFORM_ONLY

    def get(self, request):
        return Response(PlatformSettingsSerializer(PlatformSettings.load()).data)

    def patch(self, request):
        obj = PlatformSettings.load()
        before = dict(PlatformSettingsSerializer(obj).data)
        serializer = PlatformSettingsSerializer(obj, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        cache.delete(MAINTENANCE_CACHE_KEY)
        audit.record("platform.settings_changed", request=request, resource=obj, before=before,
                     after=dict(serializer.data))
        return Response(serializer.data)


def _fleet_and_booking_totals() -> dict:
    from apps.fleet.models import Vehicle
    from apps.reservations.models import Reservation

    S = Reservation.Status
    counts = dict(Reservation.objects.values_list("status").annotate(n=Count("id")))
    return {
        "vehicles_total": Vehicle.objects.count(),
        "reservations": {"total": sum(counts.values()), "active": counts.get(S.ACTIVE, 0) + counts.get(S.RETURN_PENDING, 0),
                         "completed": counts.get(S.COMPLETED, 0),
                         "cancelled": counts.get(S.CANCELLED, 0) + counts.get(S.REFUNDED, 0)},
    }


class PlatformDashboardView(APIView):
    """Only metrics backed by real data."""

    permission_classes = PLATFORM_ONLY

    def get(self, request):
        now = timezone.now()
        by_status = dict(Tenant.objects.values_list("status").annotate(n=Count("id")))
        trend = (Tenant.objects.filter(created_at__gte=now - timedelta(days=365))
                 .annotate(month=TruncMonth("created_at")).values("month").annotate(n=Count("id")).order_by("month"))
        failed = AuditLog.objects.filter(action="auth.login_failed", created_at__gte=now - timedelta(hours=24))
        return Response({
            "companies": {
                "total": sum(by_status.values()),
                "active": by_status.get(Tenant.Status.ACTIVE, 0),
                "suspended": by_status.get(Tenant.Status.SUSPENDED, 0),
                "trial": by_status.get(Tenant.Status.TRIAL, 0),
            },
            "customers_total": User.objects.filter(role=Role.CUSTOMER).count(),
            # Paid subscription invoices only, one total per currency: amounts are never added across them.
            "subscription_revenue": [
                {"currency": r["currency"], "total": f'{r["total"]:.2f}'}
                for r in SubscriptionInvoice.objects.filter(status=SubscriptionInvoice.Status.PAID)
                .values("currency").annotate(total=Sum("amount")).order_by("currency")],
            **_fleet_and_booking_totals(),
            "registration_trend": [{"month": r["month"].strftime("%Y-%m"), "count": r["n"]} for r in trend],
            "recent_registrations": TenantSerializer(
                Tenant.objects.select_related("plan").order_by("-created_at")[:5], many=True).data,
            "security": {
                "failed_logins_24h": failed.count(),
                "recent_alerts": list(AuditLog.objects.filter(action__in=["auth.login_failed", "auth.new_ip_login"])
                                      .values("created_at", "action", "ip_address")[:10]),
            },
        })


class PublicPlatformView(RetrieveAPIView):
    permission_classes = [AllowAny]
    authentication_classes: list = []
    serializer_class = PublicPlatformSerializer

    def get_object(self):
        return PlatformSettings.load()


class PublicTenantView(RetrieveAPIView):
    """Branding for a company website. Suspended companies are not public."""

    permission_classes = [AllowAny]
    authentication_classes: list = []
    serializer_class = PublicTenantSerializer
    lookup_field = "slug"
    queryset = Tenant.objects.filter(status__in=Tenant.LIVE_STATUSES)

    def handle_exception(self, exc):
        # A company that is suspended or deleted gets a clear, safe code so the website can show the right page.
        from django.http import Http404
        if isinstance(exc, Http404):
            row = Tenant.objects.filter(slug=self.kwargs.get("slug")).values_list("status", flat=True).first()
            if row in (Tenant.Status.SUSPENDED, Tenant.Status.DELETED):
                return Response({"error": {"code": f"tenant_{row}", "message": "This company is not available.", "details": None}}, status=status.HTTP_410_GONE if row == Tenant.Status.DELETED else status.HTTP_403_FORBIDDEN)
        return super().handle_exception(exc)


class PublicPlansView(ListAPIView):
    permission_classes = [AllowAny]
    authentication_classes: list = []
    serializer_class = PublicPlanSerializer
    queryset = SubscriptionPlan.objects.filter(is_active=True, archived_at__isnull=True)
    pagination_class = None


class CompanyAdminView(APIView):
    """Something a company administrator does to their OWN company: there is no id in the URL to tamper with."""

    permission_classes = [IsAuthenticated, PasswordChangeNotRequired, CustomerEmailVerified, HasRole]
    allowed_roles = {Role.COMPANY_ADMIN}
    throttle_classes = [UserRateThrottle, SensitiveWriteThrottle]

    def tenant(self, request):
        if request.user.tenant is None:
            raise PermissionDenied("Platform administrators manage companies from the platform console.")
        return request.user.tenant


class CompanySettingsView(CompanyAdminView):
    """Currency, tax, time zone and booking rules."""

    def get(self, request):
        obj, _ = TenantSettings.objects.get_or_create(tenant=self.tenant(request))
        return Response(TenantSettingsSerializer(obj).data)

    def patch(self, request):
        tenant = self.tenant(request)
        obj, _ = TenantSettings.objects.get_or_create(tenant=tenant)
        before = dict(TenantSettingsSerializer(obj).data)
        serializer = TenantSettingsSerializer(obj, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        audit.record("tenant.settings_changed", request=request, tenant=tenant, resource=tenant,
                     before=before, after=dict(serializer.data))
        return Response(serializer.data)


class CompanyLogoView(CompanyAdminView):
    parser_classes = [MultiPartParser]

    def post(self, request):
        tenant = self.tenant(request)
        file = request.FILES.get("file")
        if file is None:
            raise ValidationError({"file": "Choose an image to upload."})
        try:
            public_id = storage.upload_logo(file, tenant=tenant)
        except storage.UploadError as exc:
            raise ValidationError({"file": str(exc)})
        return self._replace(request, tenant, public_id, "tenant.logo_updated")

    def delete(self, request):
        return self._replace(request, self.tenant(request), "", "tenant.logo_removed")

    def _replace(self, request, tenant, public_id, action):
        old, tenant.logo = tenant.logo, public_id
        tenant.save(update_fields=["logo", "updated_at"])
        if old:
            storage.delete_asset(old)
        audit.record(action, request=request, tenant=tenant, resource=tenant)
        return Response({"logo": storage.public_url(public_id)})


class CompanySiteView(APIView):
    """A company administrator edits their OWN company branding and website content.

    There is no id in the URL: the company always comes from the authenticated user (no IDOR possible).
    """

    permission_classes = [IsAuthenticated, PasswordChangeNotRequired, CustomerEmailVerified, HasRole]
    allowed_roles = {Role.COMPANY_ADMIN}

    def _tenant(self, request):
        if request.user.tenant is None:
            raise PermissionDenied("Platform administrators manage companies from the platform console.")
        return request.user.tenant

    def _payload(self, tenant):
        site, _ = TenantSite.objects.get_or_create(tenant=tenant)
        return {"branding": CompanyBrandingSerializer(tenant).data, "site": TenantSiteSerializer(site).data}

    def get(self, request):
        return Response(self._payload(self._tenant(request)))

    def patch(self, request):
        tenant = self._tenant(request)
        site, _ = TenantSite.objects.get_or_create(tenant=tenant)
        before = self._payload(tenant)
        branding = CompanyBrandingSerializer(tenant, data=request.data.get("branding", {}), partial=True)
        content = TenantSiteSerializer(site, data=request.data.get("site", {}), partial=True)
        branding.is_valid(raise_exception=True)  # validate both before saving either
        content.is_valid(raise_exception=True)
        branding.save()
        content.save()
        audit.record("tenant.site_updated", request=request, tenant=tenant, resource=tenant,
                     before=before["branding"], after=self._payload(tenant)["branding"],
                     metadata={"site_fields": sorted(request.data.get("site", {}).keys())})
        return Response(self._payload(tenant))


def sitemap_xml(request):
    """Only public, indexable pages of live companies. Dashboards are never listed."""
    base = settings.FRONTEND_BASE_URL.rstrip("/")
    paths = ["/", "/features", "/how-it-works", "/pricing", "/faq", "/feedback", "/contact", "/about", "/legal/terms", "/legal/privacy"]
    for slug in Tenant.objects.filter(status__in=Tenant.LIVE_STATUSES).values_list("slug", flat=True):
        paths += [f"/rentals/{slug}", f"/rentals/{slug}/vehicles", f"/rentals/{slug}/about",
                  f"/rentals/{slug}/faq", f"/rentals/{slug}/contact", f"/rentals/{slug}/feedback",
                  f"/rentals/{slug}/services", f"/rentals/{slug}/events"]
    body = "".join(f"<url><loc>{base}{p}</loc></url>" for p in paths)
    xml = ('<?xml version="1.0" encoding="UTF-8"?>'
           f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{body}</urlset>')
    return HttpResponse(xml, content_type="application/xml")


def tenant_manifest(request, slug):
    """What a browser needs to install a company's website as an app: its name, colour, logo and start page."""
    tenant = get_object_or_404(Tenant, slug=slug, status__in=Tenant.LIVE_STATUSES)
    icons = [{"src": storage.icon_url(tenant.logo, n) or f"/api/v1/public/tenants/{tenant.slug}/icon-{n}.png",
              "sizes": f"{n}x{n}", "type": "image/png", "purpose": "any"} for n in (192, 512)]
    data = {"id": f"/rentals/{tenant.slug}", "name": tenant.name, "short_name": tenant.name[:12],
            "description": f"Rent a car from {tenant.name}.", "start_url": f"/rentals/{tenant.slug}", "scope": "/",
            "display": "standalone", "lang": "en", "background_color": "#ffffff", "theme_color": tenant.primary_color,
            "icons": icons}
    return JsonResponse(data, content_type="application/manifest+json")


def tenant_icon(request, slug, size):
    """A company without a logo still installs under its own mark: its first letter on its own colour."""
    from io import BytesIO

    from PIL import Image, ImageDraw, ImageFont

    tenant = get_object_or_404(Tenant, slug=slug, status__in=Tenant.LIVE_STATUSES)
    if size not in (180, 192, 512):
        return HttpResponse(status=404)
    colour = tenant.primary_color if len(tenant.primary_color) == 7 else "#1D4ED8"
    rgb = tuple(int(colour[i:i + 2], 16) for i in (1, 3, 5))
    ink = (7, 11, 20) if (0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]) > 150 else (255, 255, 255)
    image = Image.new("RGB", (size, size), rgb)
    draw = ImageDraw.Draw(image)
    letter = (tenant.name.strip()[:1] or "?").upper()
    font = ImageFont.load_default(size=int(size * 0.55))
    draw.text((size / 2, size / 2), letter, fill=ink, font=font, anchor="mm")
    out = BytesIO()
    image.save(out, "PNG")
    response = HttpResponse(out.getvalue(), content_type="image/png")
    response["Cache-Control"] = "public, max-age=3600"
    return response


class PlatformAdminsView(APIView):
    """Who may do what on the platform. Only an administrator with every permission can change it."""

    permission_classes = PLATFORM_ONLY

    def _rows(self):
        from apps.core.permissions import PLATFORM_PERMISSIONS, PLATFORM_ROLE_TEMPLATES

        return {"permissions": PLATFORM_PERMISSIONS, "templates": PLATFORM_ROLE_TEMPLATES,
                "admins": [{"id": str(u.pk), "email": u.email, "full_name": u.full_name,
                            "permissions": u.platform_permissions} for u in User.objects.filter(role=Role.PLATFORM_ADMIN)]}

    def get(self, request):
        return Response(self._rows())

    def post(self, request):
        """Invite a new platform administrator with a one-time temporary password, shown once."""
        import secrets
        from apps.core.permissions import PLATFORM_PERMISSIONS, PLATFORM_ROLE_TEMPLATES

        if request.user.platform_permissions is not None:
            raise PermissionDenied("Only an administrator with every permission can add platform staff.")
        email = str(request.data.get("email", "")).strip().lower()
        name = str(request.data.get("full_name", "")).strip()[:150]
        if "@" not in email or not name:
            raise ValidationError({"detail": "Enter a name and a valid email."})
        if User.objects.filter(email__iexact=email, tenant__isnull=True).exists():
            raise ValidationError({"email": "A platform account with this email already exists."})
        template = request.data.get("template")
        perms = request.data.get("permissions")
        if template:
            perms = PLATFORM_ROLE_TEMPLATES.get(template)
            if perms is None and template != "super":
                raise ValidationError({"template": "Unknown role."})
            if template == "super":
                perms = None
        if perms is not None and (not isinstance(perms, list) or any(p not in PLATFORM_PERMISSIONS for p in perms)):
            raise ValidationError({"permissions": "Unknown permission."})
        temp = secrets.token_urlsafe(12)
        user = User.objects.create_user(email, temp, full_name=name, role=Role.PLATFORM_ADMIN, is_email_verified=True,
                                        must_change_password=True, platform_permissions=perms)
        user.temp_password_expires_at = timezone.now() + timedelta(days=7)
        user.save(update_fields=["temp_password_expires_at"])
        audit.record("platform.admin_created", request=request, resource=user, after={"permissions": perms})
        return Response({**self._rows(), "temporary_password": temp}, status=201)

    def patch(self, request, user_id=None):
        from apps.core.permissions import PLATFORM_PERMISSIONS

        if request.user.platform_permissions is not None:
            raise PermissionDenied("Only an administrator with every permission can change platform roles.")
        target = get_object_or_404(User, pk=request.data.get("user"), role=Role.PLATFORM_ADMIN)
        perms = request.data.get("permissions")
        if perms is not None:
            if not isinstance(perms, list) or any(p not in PLATFORM_PERMISSIONS for p in perms):
                raise ValidationError({"permissions": "Unknown permission."})
            if target.pk == request.user.pk:
                raise ValidationError({"detail": "You cannot restrict your own account."})
        before = target.platform_permissions
        target.platform_permissions = perms
        target.save(update_fields=["platform_permissions"])
        audit.record("platform.permissions_changed", request=request, resource=target,
                     before={"permissions": before}, after={"permissions": perms})
        return Response(self._rows())
