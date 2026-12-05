from django.db.models import Q
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.generics import get_object_or_404
from rest_framework.permissions import AllowAny, BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.accounts.models import Role, User
from apps.accounts.rbac import has_perm
from apps.core.permissions import CustomerEmailVerified, PasswordChangeNotRequired, PermissionRequired, TenantScopedMixin
from apps.fleet import services as fleet
from apps.fleet.models import Vehicle
from apps.tenants.models import Tenant

from apps.core import idempotency

from . import services
from .models import PricingRule, RentalExtra, Reservation
from .serializers import (ExtraSerializer, PricingRuleSerializer, PublicExtraSerializer, QuoteInputSerializer,
                          ReservationInputSerializer, ReservationSerializer)

BASE = [IsAuthenticated, PasswordChangeNotRequired, CustomerEmailVerified]


def _quote_for(tenant, data):
    """Shared by public and staff quote endpoints. Prices are computed here, never taken from the client."""
    try:
        start, end = fleet.parse_moment(data["pickup"], tenant), fleet.parse_moment(data["return_at"], tenant)
        fleet.validate_period(start, end)
    except fleet.PeriodError as exc:
        raise ValidationError({"detail": str(exc)})
    vehicle = get_object_or_404(fleet.search_available(tenant, start, end), pk=data["vehicle"])
    try:
        return services.build_quote(tenant=tenant, vehicle=vehicle, start=start, end=end,
                                    extra_requests=[{"extra": e["extra"], "quantity": e["quantity"]}
                                                    for e in data["extras"]])
    except services.ReservationError as exc:
        raise ValidationError({"detail": str(exc)})


class PublicQuoteView(APIView):
    permission_classes = [AllowAny]
    authentication_classes: list = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "quote"

    def post(self, request, slug):
        tenant = get_object_or_404(Tenant.objects.select_related("settings"), slug=slug,
                                   status__in=Tenant.LIVE_STATUSES)
        data = QuoteInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        return Response(_quote_for(tenant, data.validated_data))


class PublicExtrasView(APIView):
    permission_classes = [AllowAny]
    authentication_classes: list = []

    def get(self, request, slug):
        tenant = get_object_or_404(Tenant, slug=slug, status__in=Tenant.LIVE_STATUSES)
        rows = RentalExtra.objects.for_tenant(tenant).filter(is_active=True)
        return Response(PublicExtraSerializer(rows, many=True).data)


class StaffQuoteView(APIView):
    permission_classes = [*BASE, PermissionRequired]
    required_permission = "reservations.view"

    def post(self, request):
        if request.user.tenant is None:
            raise PermissionDenied("Not available to platform administrators.")
        data = QuoteInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        tenant = Tenant.objects.select_related("settings").get(pk=request.user.tenant_id)
        return Response(_quote_for(tenant, data.validated_data))


class ExtraViewSet(TenantScopedMixin, viewsets.ModelViewSet):
    queryset = RentalExtra.objects.all()
    serializer_class = ExtraSerializer
    branch_field = None
    permission_classes = [*BASE, PermissionRequired]
    permission_map = {"list": "reservations.view", "retrieve": "reservations.view", "create": "pricing.manage",
                      "partial_update": "pricing.manage"}
    http_method_names = ["get", "post", "patch", "head", "options"]  # retire with is_active=false


class PricingRuleViewSet(TenantScopedMixin, viewsets.ModelViewSet):
    queryset = PricingRule.objects.all()
    serializer_class = PricingRuleSerializer
    branch_field = None
    permission_classes = [*BASE, PermissionRequired]
    permission_map = {"list": "pricing.manage", "retrieve": "pricing.manage", "create": "pricing.manage",
                      "partial_update": "pricing.manage"}
    http_method_names = ["get", "post", "patch", "head", "options"]


class ReservationAccess(BasePermission):
    """Customers: only their own reservations. Staff: by permission (and branch, via the queryset)."""

    CUSTOMER_ACTIONS = {"list", "retrieve", "create", "cancel"}
    STAFF_MAP = {"list": "reservations.view", "retrieve": "reservations.view", "create": "reservations.manage",
                 "cancel": "reservations.manage"}

    def has_permission(self, request, view):
        user = request.user
        if user.role == Role.CUSTOMER:
            return view.action in self.CUSTOMER_ACTIONS
        code = self.STAFF_MAP.get(view.action)
        return bool(code) and has_perm(user, code) and user.tenant is not None


class ReservationViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    serializer_class = ReservationSerializer
    permission_classes = [*BASE, ReservationAccess]
    filterset_fields = ["status", "vehicle", "pickup_branch", "source"]

    def get_throttles(self):
        if self.action == "create":
            t = ScopedRateThrottle()
            self.throttle_scope = "booking"
            return [t]
        return super().get_throttles()

    def get_queryset(self):
        user = self.request.user
        qs = (Reservation.objects.select_related("vehicle", "customer", "pickup_branch", "return_branch")
              .prefetch_related("history"))
        term = (self.request.query_params.get("q") or "").strip()
        if user.role == Role.CUSTOMER:
            qs = qs.filter(customer=user, tenant=user.tenant)
            return qs.filter(reference__icontains=term) if term else qs
        qs = qs.filter(tenant=user.tenant)
        if user.is_branch_restricted:
            qs = qs.filter(pickup_branch_id=user.branch_id) if user.branch_id else qs.none()
        if term:
            qs = qs.filter(Q(reference__icontains=term) | Q(customer__full_name__icontains=term)
                           | Q(customer__email__icontains=term))
        return qs

    def create(self, request):
        user = request.user
        data = ReservationInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        tenant = Tenant.objects.select_related("settings").get(pk=user.tenant_id)
        if user.role == Role.CUSTOMER:
            customer, created_by, source = user, None, Reservation.Source.ONLINE
        else:
            if not v.get("customer"):
                raise ValidationError({"customer": "Choose the customer this reservation is for."})
            customer = get_object_or_404(User.objects.filter(tenant=tenant, role=Role.CUSTOMER, is_active=True),
                                         pk=v["customer"])
            created_by, source = user, Reservation.Source.WALK_IN
            if user.is_branch_restricted and not Vehicle.objects.filter(
                    pk=v["vehicle"], tenant=tenant, branch_id=user.branch_id).exists():
                raise ValidationError({"vehicle": "This vehicle is not at your branch."})
        try:
            start, end = fleet.parse_moment(v["pickup"], tenant), fleet.parse_moment(v["return_at"], tenant)
            reservation, created = services.create_reservation(
                request=request, tenant=tenant, customer=customer, vehicle_id=v["vehicle"], start=start, end=end,
                extra_requests=[{"extra": e["extra"], "quantity": e["quantity"]} for e in v["extras"]],
                return_branch_id=v["return_branch"], accept_terms=v["accept_terms"], created_by=created_by,
                source=source, idempotency_key=idempotency.key_from(request),
                expected_total=v.get("expected_total"), notes=v["notes"])
        except fleet.PeriodError as exc:
            raise ValidationError({"detail": str(exc)})
        except services.PriceChanged as exc:
            return Response({"error": {"code": "price_changed", "message": "The price changed. Please review it.",
                                       "details": exc.quote}}, status=status.HTTP_409_CONFLICT)
        except services.ReservationError as exc:
            msg = str(exc)
            http = status.HTTP_409_CONFLICT if "booked" in msg or "not available" in msg else status.HTTP_400_BAD_REQUEST
            return Response({"error": {"code": "reservation_rejected", "message": msg, "details": None}}, status=http)
        if created:
            services.send_created_email(reservation)
        return Response(ReservationSerializer(self.get_queryset().get(pk=reservation.pk)).data,
                        status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        reservation = self.get_object()
        try:
            services.cancel_reservation(reservation, by=request.user, reason=str(request.data.get("reason", "")),
                                        request=request)
        except services.ReservationError as exc:
            raise ValidationError({"detail": str(exc)})
        return Response(ReservationSerializer(self.get_queryset().get(pk=reservation.pk)).data)


class PublicBranchesView(APIView):
    """Pickup/return locations shown on the company website."""

    permission_classes = [AllowAny]
    authentication_classes: list = []

    def get(self, request, slug):
        from apps.branches.models import Branch

        tenant = get_object_or_404(Tenant, slug=slug, status__in=Tenant.LIVE_STATUSES)
        rows = Branch.objects.for_tenant(tenant).filter(is_active=True).values("id", "name", "city")
        return Response(list(rows))
