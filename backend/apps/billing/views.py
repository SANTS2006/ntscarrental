from decimal import Decimal

from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.generics import get_object_or_404
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle
from rest_framework.views import APIView

from apps.audit import services as audit
from apps.core.permissions import IsPlatformAdmin, PasswordChangeNotRequired, platform_perm
from apps.core.throttling import SensitiveWriteThrottle
from apps.payments import gateway
from apps.tenants.models import SubscriptionPlan, Tenant
from apps.tenants.views import PLATFORM_ONLY, CompanyAdminView

from apps.core import idempotency

from . import limits, revenue, services
from .models import PlatformWithdrawal
from .models import SubscriptionInvoice as Invoice


class InvoiceSerializer(serializers.ModelSerializer):
    tenant_name = serializers.CharField(source="tenant.name", read_only=True)

    class Meta:
        model = Invoice
        fields = ["id", "number", "tenant", "tenant_name", "plan", "plan_name", "months", "amount", "currency",
                  "status", "due_date", "period_start", "period_end", "paid_at", "method", "external_reference",
                  "notes", "created_at"]
        read_only_fields = fields


class PlanChoiceSerializer(serializers.ModelSerializer):
    class Meta:
        model = SubscriptionPlan
        fields = ["id", "name", "code", "billing_period", "price", "currency", "max_vehicles", "max_branches",
                  "max_staff", "storage_mb"]


class CompanySubscriptionView(CompanyAdminView):
    """A company's own plan, what it uses of it, its invoices and the plans it can buy."""

    def get(self, request):
        tenant = Tenant.objects.select_related("plan").get(pk=self.tenant(request).pk)
        until = services.paid_through(tenant)
        return Response({
            "plan": PlanChoiceSerializer(tenant.plan).data if tenant.plan else None,
            "state": services.state(tenant),
            "paid_through": until,
            "usage": limits.usage(tenant),
            "limits": limits.of_plan(tenant.plan),
            "online_payments": gateway.is_configured(),
            "plans": [
                {**row, "price_now": str(c["amount"]), "credit": str(c["credit"]),
                 "switch_after": c["switch_after"]}
                for row, c in ((PlanChoiceSerializer(p).data, services.proration(tenant, p))
                               for p in SubscriptionPlan.objects.filter(is_active=True, archived_at__isnull=True)
                               if services.self_service(p))],
            "invoices": InvoiceSerializer(
                Invoice.objects.filter(tenant=tenant).select_related("tenant")[:50], many=True).data,
        })


class CompanyCheckoutView(CompanyAdminView):
    """Start paying online. The price comes from the plan, never from the request."""

    def post(self, request):
        tenant = self.tenant(request)
        plan = get_object_or_404(SubscriptionPlan, code=str(request.data.get("plan", "")), is_active=True)
        try:
            checkout = services.start_checkout(request=request, tenant=tenant, plan=plan)
        except services.BillingError as exc:
            raise ValidationError({"detail": str(exc)})
        except services.Unavailable as exc:
            return Response({"error": {"code": "gateway_unavailable", "message": str(exc), "details": None}},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response({"redirect_url": checkout.redirect_url, "invoice": checkout.invoice.number},
                        status=status.HTTP_201_CREATED)


class NewInvoiceSerializer(serializers.Serializer):
    tenant = serializers.PrimaryKeyRelatedField(queryset=Tenant.objects.all())
    plan = serializers.PrimaryKeyRelatedField(queryset=SubscriptionPlan.objects.all())
    months = serializers.IntegerField(min_value=1, max_value=60, required=False)
    amount = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("0.01"), required=False)
    notes = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


class RecordSerializer(serializers.Serializer):
    method = serializers.ChoiceField(choices=[m for m in Invoice.Method.choices if m[0] != Invoice.Method.MONIME])
    reference = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")


class PlatformInvoiceViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Platform administrator: all subscription invoices, and money received outside the app."""

    permission_classes = PLATFORM_ONLY
    throttle_classes = [UserRateThrottle, SensitiveWriteThrottle]
    serializer_class = InvoiceSerializer
    queryset = Invoice.objects.select_related("tenant")
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ["status", "tenant"]

    def create(self, request):
        data = NewInvoiceSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        try:
            invoice = services.open_invoice(
                tenant=v["tenant"], plan=v["plan"], months=v.get("months") or services.MONTHS.get(v["plan"].billing_period, 1),
                amount=v.get("amount"), notes=v["notes"], actor=request.user, request=request)
        except services.BillingError as exc:
            raise ValidationError({"detail": str(exc)})
        return Response(InvoiceSerializer(invoice).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path="record-payment")
    def record_payment(self, request, pk=None):
        invoice = self.get_object()
        if invoice.status != Invoice.Status.OPEN:
            raise ValidationError({"detail": "Only an invoice awaiting payment can be marked as paid."})
        data = RecordSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        invoice, _ = services.mark_paid(invoice.pk, method=data.validated_data["method"],
                                        external_reference=data.validated_data["reference"], actor=request.user,
                                        request=request)
        return Response(InvoiceSerializer(invoice).data)

    @action(detail=True, methods=["post"])
    def void(self, request, pk=None):
        invoice = self.get_object()
        if not Invoice.objects.filter(pk=invoice.pk, status=Invoice.Status.OPEN).update(status=Invoice.Status.VOID):
            raise ValidationError({"detail": "Only an invoice awaiting payment can be cancelled."})
        audit.record("subscription.invoice_voided", request=request, tenant=invoice.tenant, resource=invoice)
        invoice.refresh_from_db()
        return Response(InvoiceSerializer(invoice).data)


class PlatformWithdrawalSerializer(serializers.ModelSerializer):
    made_by_name = serializers.CharField(source="made_by.full_name", read_only=True, default="")
    reversed_by_name = serializers.CharField(source="reversed_by.full_name", read_only=True, default="")

    class Meta:
        model = PlatformWithdrawal
        fields = ["id", "reference", "currency", "amount", "balance_before", "balance_after", "method", "destination",
                  "external_reference", "purpose", "status", "made_by_name", "reversed_by_name", "reversed_at",
                  "reversal_reason", "created_at"]
        read_only_fields = fields


class PlatformWithdrawalViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Platform administrator only: withdraw the subscription money the platform has received."""

    permission_classes = [*PLATFORM_ONLY, platform_perm("finance.withdraw")]
    throttle_classes = [UserRateThrottle, SensitiveWriteThrottle]
    serializer_class = PlatformWithdrawalSerializer
    queryset = PlatformWithdrawal.objects.select_related("made_by", "reversed_by")
    filterset_fields = ["status", "method"]

    def create(self, request):
        d = request.data
        try:
            w, created = revenue.withdraw(request=request, actor=request.user, amount=d.get("amount"),
                                          method=d.get("method"), destination=d.get("destination", ""),
                                          external_reference=d.get("reference", ""), purpose=d.get("purpose", ""),
                                          idempotency_key=idempotency.key_from(request))
        except revenue.RevenueError as exc:
            raise ValidationError({"detail": str(exc)})
        return Response(PlatformWithdrawalSerializer(w).data, status=status.HTTP_201_CREATED if created else 200)

    @action(detail=False, methods=["get"])
    def balance(self, request):
        return Response({k: str(v) if k != "currency" else v for k, v in revenue.balance().items()})

    @action(detail=True, methods=["post"])
    def reverse(self, request, pk=None):
        try:
            w = revenue.reverse(request=request, actor=request.user, withdrawal=self.get_object(),
                                reason=request.data.get("reason", ""))
        except revenue.RevenueError as exc:
            raise ValidationError({"detail": str(exc)})
        return Response(PlatformWithdrawalSerializer(w).data)
