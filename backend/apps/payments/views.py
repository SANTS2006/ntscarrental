import json

from django.db import IntegrityError, transaction
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework.throttling import UserRateThrottle
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.filters import SearchFilter
from rest_framework.generics import get_object_or_404
from rest_framework.permissions import AllowAny, BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.accounts.models import Role
from apps.accounts.rbac import has_perm
from apps.billing import services as billing
from apps.billing.models import SubscriptionCheckout
from apps.core.permissions import CustomerEmailVerified, PasswordChangeNotRequired
from apps.reservations.models import Reservation

from apps.core import idempotency
from apps.core.throttling import SensitiveWriteThrottle

from . import gateway, services, withdrawals
from .models import Payment, PaymentWebhook, Receipt, Refund, Withdrawal

BASE = [IsAuthenticated, PasswordChangeNotRequired, CustomerEmailVerified]
OFFICE_METHODS = [Payment.Method.CASH, Payment.Method.MOBILE_MONEY_OFFLINE, Payment.Method.OTHER]


class PaymentSerializer(serializers.ModelSerializer):
    reservation_reference = serializers.CharField(source="reservation.reference", read_only=True)
    receipt_id = serializers.SerializerMethodField()

    class Meta:
        model = Payment
        fields = ["id", "reference", "reservation", "reservation_reference", "method", "is_gateway", "status",
                  "currency", "amount", "rental_part", "deposit_part", "refunded_amount", "redirect_url",
                  "external_reference", "notes", "failure_reason", "paid_at", "created_at", "receipt_id"]
        read_only_fields = fields

    def get_receipt_id(self, obj):
        r = getattr(obj, "receipt", None)
        return str(r.pk) if r else None


class ReceiptSerializer(serializers.ModelSerializer):
    class Meta:
        model = Receipt
        fields = ["id", "number", "content", "emailed_at", "created_at"]
        read_only_fields = fields


class RefundSerializer(serializers.ModelSerializer):
    payment_reference = serializers.CharField(source="payment.reference", read_only=True)
    currency = serializers.CharField(source="payment.currency", read_only=True)

    class Meta:
        model = Refund
        fields = ["id", "payment", "payment_reference", "currency", "amount", "reason", "status", "external_reference",
                  "system_generated", "created_at"]
        read_only_fields = fields


def _staff_reservation(user, reservation_id, perm):
    """Reservation lookup honouring tenant + branch isolation. Foreign/hidden ids are simply 404."""
    if user.role == Role.CUSTOMER or user.tenant is None or not has_perm(user, perm):
        raise PermissionDenied("You do not have permission to perform this action.")
    qs = Reservation.objects.filter(tenant=user.tenant)
    if user.is_branch_restricted:
        qs = qs.filter(pickup_branch_id=user.branch_id) if user.branch_id else qs.none()
    return get_object_or_404(qs, pk=reservation_id)


class InitiatePaymentView(APIView):
    """Start an online (Monime) payment. The amount is computed on the server from the reservation."""

    permission_classes = BASE
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "payment"

    def post(self, request):
        user = request.user
        rid = request.data.get("reservation")
        if user.role == Role.CUSTOMER:
            reservation = get_object_or_404(Reservation.objects.filter(customer=user, tenant=user.tenant), pk=rid)
        else:
            reservation = _staff_reservation(user, rid, "payments.record")
        try:
            payment = services.initiate_online(request=request, reservation=reservation, actor=user,
                                               amount=request.data.get("amount"))
        except services.PaymentError as exc:
            raise ValidationError({"detail": str(exc)})
        except services.GatewayUnavailable as exc:
            return Response({"error": {"code": "gateway_unavailable", "message": str(exc), "details": None}},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response(PaymentSerializer(payment).data, status=status.HTTP_201_CREATED)


class RecordPaymentView(APIView):
    """Cashier records money received at the office (cash or other configured offline method)."""

    permission_classes = BASE

    def post(self, request):
        user = request.user
        reservation = _staff_reservation(user, request.data.get("reservation"), "payments.record")
        method = request.data.get("method")
        if method not in OFFICE_METHODS:
            raise ValidationError({"method": f"Allowed values: {[m.value for m in OFFICE_METHODS]}"})
        try:
            payment, created = services.record_offline(
                request=request, reservation=reservation, actor=user, amount=request.data.get("amount"),
                method=method, external_reference=str(request.data.get("reference", "")),
                notes=str(request.data.get("notes", "")), idempotency_key=idempotency.key_from(request))
        except services.PaymentError as exc:
            raise ValidationError({"detail": str(exc)})
        return Response(PaymentSerializer(payment).data, status=status.HTTP_201_CREATED if created else 200)


class PaymentViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    permission_classes = BASE
    serializer_class = PaymentSerializer
    filter_backends = [DjangoFilterBackend, SearchFilter]
    filterset_fields = ["status", "method", "reservation"]
    search_fields = ["reference", "reservation__reference", "reservation__customer__full_name",
                     "reservation__customer__email"]

    def get_queryset(self):
        user = self.request.user
        qs = Payment.objects.select_related("reservation", "receipt")
        if user.role == Role.CUSTOMER:
            return qs.filter(customer=user, tenant=user.tenant)
        if user.tenant is None or not has_perm(user, "payments.view") and not has_perm(user, "payments.record"):
            raise PermissionDenied("You do not have permission to view payments.")
        qs = qs.filter(tenant=user.tenant)
        if user.role == Role.CASHIER:  # a cashier only ever sees their own records
            qs = qs.filter(recorded_by=user)
        elif user.is_branch_restricted:
            qs = qs.filter(branch_id=user.branch_id) if user.branch_id else qs.none()
        return qs


class ReceiptViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    permission_classes = BASE
    serializer_class = ReceiptSerializer

    def get_queryset(self):
        user = self.request.user
        qs = Receipt.objects.select_related("payment")
        if user.role == Role.CUSTOMER:
            return qs.filter(payment__customer=user, tenant=user.tenant)
        if user.tenant is None or not (has_perm(user, "payments.view") or has_perm(user, "payments.record")):
            raise PermissionDenied("You do not have permission to view receipts.")
        qs = qs.filter(tenant=user.tenant)
        if user.role == Role.CASHIER:
            return qs.filter(payment__recorded_by=user)
        if user.is_branch_restricted:
            return qs.filter(payment__branch_id=user.branch_id) if user.branch_id else qs.none()
        return qs

    @action(detail=True, methods=["post"])
    def email(self, request, pk=None):
        receipt = self.get_object()
        if request.user.role == Role.CUSTOMER or not has_perm(request.user, "payments.record"):
            raise PermissionDenied("You do not have permission to email receipts.")
        services.send_receipt_email(receipt)
        return Response({"detail": "Receipt emailed to the customer."})


class RefundViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    throttle_classes = [UserRateThrottle, SensitiveWriteThrottle]
    permission_classes = BASE
    serializer_class = RefundSerializer
    filterset_fields = ["status"]

    def _require(self, perm):
        u = self.request.user
        if u.role == Role.CUSTOMER or u.tenant is None or not has_perm(u, perm):
            raise PermissionDenied("You do not have permission to perform this action.")

    def get_queryset(self):
        u = self.request.user
        if u.role == Role.CUSTOMER or u.tenant is None or not (has_perm(u, "payments.view")
                                                               or has_perm(u, "payments.record")):
            raise PermissionDenied("You do not have permission to view refunds.")
        qs = Refund.objects.select_related("payment").filter(tenant=u.tenant)
        if u.role == Role.CASHIER:
            return qs.filter(requested_by=u)
        if u.is_branch_restricted:
            return qs.filter(payment__branch_id=u.branch_id) if u.branch_id else qs.none()
        return qs

    def create(self, request):
        if not (has_perm(request.user, "payments.record") or has_perm(request.user, "refunds.manage")):
            raise PermissionDenied("You do not have permission to request refunds.")
        payment = get_object_or_404(Payment.objects.filter(tenant=request.user.tenant), pk=request.data.get("payment"))
        if request.user.is_branch_restricted and payment.branch_id != request.user.branch_id:
            raise ValidationError({"payment": "Not found."})
        try:
            refund = services.request_refund(request=request, actor=request.user, payment=payment,
                                             amount=request.data.get("amount"), reason=str(request.data.get("reason", "")),
                                             idempotency_key=idempotency.key_from(request))
        except services.PaymentError as exc:
            raise ValidationError({"detail": str(exc)})
        return Response(RefundSerializer(refund).data, status=status.HTTP_201_CREATED)

    def _act(self, request, fn, **kw):
        self._require("refunds.manage")
        refund = self.get_object()
        try:
            return Response(RefundSerializer(fn(request=request, actor=request.user, refund=refund, **kw)).data)
        except services.PaymentError as exc:
            raise ValidationError({"detail": str(exc)})

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        return self._act(request, services.decide_refund, approve=True)

    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        return self._act(request, services.decide_refund, approve=False)

    @action(detail=True, methods=["post"])
    def process(self, request, pk=None):
        return self._act(request, services.process_refund, external_reference=str(request.data.get("reference", "")))


class MonimeWebhookView(APIView):
    """Receives Monime events. Nothing is trusted from the body: the signature is verified, the event is stored once
    (replay protection), and the outcome is decided only from a fresh GET of the checkout session."""

    authentication_classes: list = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]  # gateway bursts must not hit the anonymous visitor limit
    throttle_scope = "webhook"

    def post(self, request):
        raw = request.body
        if not gateway.verify_signature(raw, request.headers.get("monime-signature", "")):
            return Response({"error": {"code": "invalid_signature", "message": "Invalid signature.", "details": None}},
                            status=status.HTTP_401_UNAUTHORIZED)
        try:
            payload = json.loads(raw)
            event, obj = payload["event"], payload.get("object") or {}
            event_id, name = str(event["id"])[:100], str(event["name"])[:60]
        except (ValueError, KeyError, TypeError):
            return Response({"detail": "Malformed event."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            with transaction.atomic():
                record = PaymentWebhook.objects.create(event_id=event_id, event_name=name,
                                                       object_id=str(obj.get("id", ""))[:100])
        except IntegrityError:
            return Response({"status": "duplicate"})  # already handled: acknowledge so Monime stops retrying
        outcome = "ignored"
        if name in ("checkout_session.completed", "checkout_session.expired", "checkout_session.cancelled") \
                and obj.get("type") == "checkout_session":
            payment = Payment.objects.filter(gateway_session_id=str(obj.get("id", ""))).first()
            checkout = None if payment else SubscriptionCheckout.objects.filter(
                session_id=str(obj.get("id", "")) or "-").first()  # a company paying for its plan
            if payment is None and checkout is None:
                outcome = "unknown_session"
            else:
                try:
                    if payment:
                        outcome = services.apply_session(payment,
                                                         gateway.get_checkout_session(payment.gateway_session_id))
                    else:
                        outcome = billing.apply_session(checkout, gateway.get_checkout_session(checkout.session_id),
                                                        request=request)
                except Exception as exc:
                    record.delete()  # an unprocessed event must not count as "already handled" on retry
                    if not isinstance(exc, gateway.GatewayError):
                        raise
                    record.pk = None
                    return Response({"detail": "Could not verify; retry later."},
                                    status=status.HTTP_503_SERVICE_UNAVAILABLE)
        PaymentWebhook.objects.filter(pk=record.pk).update(outcome=outcome)
        return Response({"status": outcome})


class WithdrawalSerializer(serializers.ModelSerializer):
    made_by_name = serializers.SerializerMethodField()
    reversed_by_name = serializers.SerializerMethodField()

    class Meta:
        model = Withdrawal
        fields = ["id", "reference", "currency", "amount", "balance_before", "balance_after", "method",
                  "destination", "external_reference", "purpose", "status", "made_by_name", "reversed_by_name",
                  "reversed_at", "reversal_reason", "created_at"]
        read_only_fields = fields

    def get_made_by_name(self, o):
        return o.made_by.full_name if o.made_by else ""

    def get_reversed_by_name(self, o):
        return o.reversed_by.full_name if o.reversed_by else ""


class WithdrawalViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Withdrawals are for the company administrator and staff granted `withdrawals.manage`."""

    throttle_classes = [UserRateThrottle, SensitiveWriteThrottle]
    permission_classes = BASE
    serializer_class = WithdrawalSerializer
    filter_backends = [DjangoFilterBackend, SearchFilter]
    filterset_fields = ["status", "method"]
    search_fields = ["reference", "destination", "external_reference", "purpose"]

    def _check(self):
        u = self.request.user
        if u.role == Role.CUSTOMER or u.tenant is None or not has_perm(u, "withdrawals.manage"):
            raise PermissionDenied("You do not have permission to manage withdrawals.")

    def get_queryset(self):
        self._check()
        return Withdrawal.objects.select_related("made_by", "reversed_by").filter(tenant=self.request.user.tenant)

    def create(self, request):
        self._check()
        d = request.data
        try:
            w, created = withdrawals.make_withdrawal(
                request=request, actor=request.user, amount=d.get("amount"), method=d.get("method"),
                destination=d.get("destination", ""), external_reference=d.get("reference", ""),
                purpose=d.get("purpose", ""), idempotency_key=idempotency.key_from(request))
        except services.PaymentError as exc:
            raise ValidationError({"detail": str(exc)})
        return Response(WithdrawalSerializer(w).data, status=status.HTTP_201_CREATED if created else 200)

    @action(detail=False, methods=["get"])
    def balance(self, request):
        self._check()
        s = withdrawals.balance_summary(request.user.tenant)
        return Response({k: str(v) if k != "currency" else v for k, v in s.items()})

    @action(detail=True, methods=["post"])
    def reverse(self, request, pk=None):
        w = self.get_object()
        try:
            w = withdrawals.reverse_withdrawal(request=request, actor=request.user, withdrawal=w,
                                               reason=str(request.data.get("reason", "")))
        except services.PaymentError as exc:
            raise ValidationError({"detail": str(exc)})
        return Response(WithdrawalSerializer(w).data)
