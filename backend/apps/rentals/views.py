from decimal import Decimal

from django.db.models import Q
from django.http import HttpResponse
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.generics import get_object_or_404
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import Role
from apps.accounts.rbac import has_perm
from apps.core.permissions import CustomerEmailVerified, PasswordChangeNotRequired
from apps.payments.services import deposit_due, rental_due
from apps.reservations.models import Reservation

from . import pdf, services
from .models import AgreementSignature, RentalAgreement, VehicleHandover, VehicleReturn

BASE = [IsAuthenticated, PasswordChangeNotRequired, CustomerEmailVerified]


def _pdf_response(data: bytes, name: str) -> HttpResponse:
    res = HttpResponse(data, content_type="application/pdf")
    res["Content-Disposition"] = f'attachment; filename="{name}.pdf"'
    res["Cache-Control"] = "private, no-store"
    return res


def _staff(user, perm="handover.process"):
    if user.role == Role.CUSTOMER or user.tenant is None or not has_perm(user, perm):
        raise PermissionDenied("You do not have permission to perform this action.")


def _scoped_reservations(user, *branch_fields):
    qs = Reservation.objects.filter(tenant=user.tenant)
    if user.is_branch_restricted:
        if not user.branch_id:
            return qs.none()
        cond = Q()
        for f in branch_fields:
            cond |= Q(**{f: user.branch_id})
        qs = qs.filter(cond)
    return qs


def _bad(exc):
    raise ValidationError({"detail": str(exc)})


class SignatureSerializer(serializers.ModelSerializer):
    class Meta:
        model = AgreementSignature
        fields = ["role", "typed_name", "created_at"]


class AgreementSerializer(serializers.ModelSerializer):
    reservation_reference = serializers.CharField(source="reservation.reference", read_only=True)
    signatures = SignatureSerializer(many=True, read_only=True)

    class Meta:
        model = RentalAgreement
        fields = ["id", "number", "reservation", "reservation_reference", "status", "content", "content_hash",
                  "signatures", "created_at"]
        read_only_fields = fields


class AgreementViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Customers see and sign their own agreements; staff see their company's (branch-scoped)."""

    permission_classes = BASE
    serializer_class = AgreementSerializer
    filterset_fields = ["reservation", "status"]

    def get_queryset(self):
        user = self.request.user
        qs = RentalAgreement.objects.select_related("reservation").prefetch_related("signatures")
        if user.role == Role.CUSTOMER:
            return qs.filter(reservation__customer=user, tenant=user.tenant)
        _staff(user, "reservations.view")
        return qs.filter(reservation__in=_scoped_reservations(user, "pickup_branch_id", "return_branch_id"))

    @action(detail=True, methods=["post"])
    def sign(self, request, pk=None):
        agreement = self.get_object()
        if request.user.role == Role.CUSTOMER:
            role = "customer"
        else:
            _staff(request.user)
            role = "company"
        try:
            services.sign_agreement(request=request, agreement=agreement, user=request.user,
                                    typed_name=request.data.get("typed_name", ""), accept=request.data.get("accept"),
                                    role=role)
        except services.RentalError as exc:
            _bad(exc)
        return Response(AgreementSerializer(self.get_queryset().get(pk=agreement.pk)).data)

    @action(detail=True, methods=["get"])
    def pdf(self, request, pk=None):
        agreement = self.get_object()
        return _pdf_response(pdf.agreement_pdf(agreement), agreement.number)


class IssueAgreementView(APIView):
    """Staff can (re)obtain the agreement of a confirmed reservation if it is missing."""

    permission_classes = BASE

    def post(self, request, reservation_id):
        _staff(request.user)
        r = get_object_or_404(_scoped_reservations(request.user, "pickup_branch_id"), pk=reservation_id)
        if r.status not in (Reservation.Status.CONFIRMED, Reservation.Status.AWAITING_COLLECTION):
            _bad("Agreements are issued for confirmed reservations.")
        agreement = services.issue_agreement(r)
        return Response(AgreementSerializer(agreement).data, status=status.HTTP_201_CREATED)


class DamageItem(serializers.Serializer):
    area = serializers.CharField(max_length=80)
    description = serializers.CharField(max_length=300)


class HandoverInput(serializers.Serializer):
    identity_verified = serializers.BooleanField()
    licence_verified = serializers.BooleanField()
    mileage_km = serializers.IntegerField(min_value=0, max_value=10_000_000)
    fuel_level = serializers.IntegerField(min_value=0, max_value=8)
    existing_damage = DamageItem(many=True, required=False, default=list)
    accessories = serializers.ListField(child=serializers.CharField(max_length=80), max_length=30, required=False, default=list)
    notes = serializers.CharField(max_length=2000, required=False, allow_blank=True, default="")
    customer_ack_name = serializers.CharField(max_length=150, min_length=3)


class ChargeItem(serializers.Serializer):
    label = serializers.CharField(max_length=120)
    amount = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("0.01"))


class ReturnInput(serializers.Serializer):
    mileage_km = serializers.IntegerField(min_value=0, max_value=10_000_000)
    fuel_level = serializers.IntegerField(min_value=0, max_value=8)
    exterior_notes = serializers.CharField(max_length=2000, required=False, allow_blank=True, default="")
    interior_notes = serializers.CharField(max_length=2000, required=False, allow_blank=True, default="")
    new_damage = DamageItem(many=True, required=False, default=list)
    other_charges = ChargeItem(many=True, required=False, default=list)


def _row(r: Reservation) -> dict:
    return {"id": str(r.pk), "reference": r.reference, "status": r.status, "customer": r.customer.full_name,
            "phone": r.customer.phone, "vehicle": f"{r.vehicle.name} ({r.vehicle.registration_number})",
            "mileage_km": r.vehicle.mileage_km, "start_at": r.start_at, "end_at": r.end_at,
            "rental_due": str(rental_due(r)), "deposit_due": str(deposit_due(r)), "currency": r.currency,
            "agreement": ({"id": str(r.agreement.pk), "status": r.agreement.status} if hasattr(r, "agreement") else None),
            "pickup_branch": r.pickup_branch.name, "return_branch": r.return_branch.name}


class RentalBoardView(APIView):
    """Work queue: collections (this branch), active rentals and returns awaiting inspection (return branch)."""

    permission_classes = BASE

    def get(self, request):
        _staff(request.user)
        S = Reservation.Status
        related = ("customer", "vehicle", "pickup_branch", "return_branch", "agreement")
        collect = _scoped_reservations(request.user, "pickup_branch_id").filter(status__in=[S.CONFIRMED, S.AWAITING_COLLECTION])
        out = _scoped_reservations(request.user, "return_branch_id", "pickup_branch_id").filter(status__in=[S.ACTIVE, S.RETURN_PENDING])
        inspect = _scoped_reservations(request.user, "return_branch_id").filter(status=S.RETURNED)
        return Response({
            "collections": [_row(r) for r in collect.select_related(*related).order_by("start_at")[:100]],
            "active": [_row(r) for r in out.select_related(*related).order_by("end_at")[:100]],
            "inspections": [_row(r) for r in inspect.select_related(*related).order_by("end_at")[:100]],
        })


class HandoverView(APIView):
    permission_classes = BASE

    def post(self, request, reservation_id):
        _staff(request.user)
        r = get_object_or_404(_scoped_reservations(request.user, "pickup_branch_id"), pk=reservation_id)
        data = HandoverInput(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            h = services.perform_handover(request=request, actor=request.user, reservation=r, data=data.validated_data)
        except services.RentalError as exc:
            _bad(exc)
        return Response({"id": str(h.pk), "reservation": r.reference}, status=status.HTTP_201_CREATED)


class ReturnView(APIView):
    permission_classes = BASE

    def post(self, request, reservation_id):
        _staff(request.user)
        r = get_object_or_404(_scoped_reservations(request.user, "return_branch_id", "pickup_branch_id"), pk=reservation_id)
        data = ReturnInput(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            x = services.perform_return(request=request, actor=request.user, reservation=r, data=data.validated_data)
        except services.RentalError as exc:
            _bad(exc)
        return Response({"id": str(x.pk), "charges": x.charges, "total_charges": str(x.total_charges)},
                        status=status.HTTP_201_CREATED)


class InspectionView(APIView):
    permission_classes = BASE

    def post(self, request, reservation_id):
        _staff(request.user)
        r = get_object_or_404(_scoped_reservations(request.user, "return_branch_id"), pk=reservation_id)
        passed = request.data.get("passed")
        if not isinstance(passed, bool):
            raise ValidationError({"passed": "Send true or false."})
        try:
            services.complete_inspection(request=request, actor=request.user, reservation=r, passed=passed,
                                         notes=str(request.data.get("notes", ""))[:2000])
        except services.RentalError as exc:
            _bad(exc)
        return Response({"detail": "Rental completed."})


class ReportView(APIView):
    """Handover / return PDF. Staff (scoped) or the customer who rented."""

    permission_classes = BASE
    model = None

    def get(self, request, reservation_id):
        user = request.user
        if user.role == Role.CUSTOMER:
            qs = Reservation.objects.filter(customer=user, tenant=user.tenant)
        else:
            _staff(user, "reservations.view")
            qs = _scoped_reservations(user, "pickup_branch_id", "return_branch_id")
        r = get_object_or_404(qs, pk=reservation_id)
        record = get_object_or_404(self.model.objects.select_related("reservation__vehicle", "reservation__customer",
                                                                     "performed_by"), reservation=r)
        render = pdf.handover_pdf if self.model is VehicleHandover else pdf.return_pdf
        return _pdf_response(render(record), f"{r.reference}-{self.model.__name__}")


class HandoverReport(ReportView):
    model = VehicleHandover


class ReturnReport(ReportView):
    model = VehicleReturn
