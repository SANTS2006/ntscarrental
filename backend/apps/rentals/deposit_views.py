"""Inspection photos, damage records, before/after comparison, deposit ledger and disputes."""
from decimal import Decimal
from datetime import timedelta

from django.urls import path
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.generics import get_object_or_404
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import Role
from apps.audit import services as audit
from apps.core import storage
from apps.reservations.models import Reservation

from . import deposits
from .models import DamageRecord, DepositDispute, DepositEntry, InspectionPhoto, VehicleHandover, VehicleReturn
from .views import BASE, _scoped_reservations, _staff

R = Reservation.Status
URL_TTL = 120
EDIT_WINDOW = timedelta(hours=1)


def _bad(msg):
    raise ValidationError({"detail": str(msg)})


def _reservation_for(user, reservation_id, perm="reservations.view"):
    """Customers: their own booking. Staff: permission + branch scope (pickup or return branch)."""
    if user.role == Role.CUSTOMER:
        return get_object_or_404(Reservation.objects.filter(customer=user, tenant=user.tenant), pk=reservation_id)
    _staff(user, perm)
    return get_object_or_404(_scoped_reservations(user, "pickup_branch_id", "return_branch_id"), pk=reservation_id)


class PhotoSerializer(serializers.ModelSerializer):
    class Meta:
        model = InspectionPhoto
        fields = ["id", "stage", "caption", "created_at"]


class DamageSerializer(serializers.ModelSerializer):
    vehicle_name = serializers.CharField(source="vehicle.name", read_only=True)

    class Meta:
        model = DamageRecord
        fields = ["id", "vehicle", "vehicle_name", "reservation", "found_at", "area", "description", "severity",
                  "estimated_cost", "status", "repair_notes", "created_at"]
        read_only_fields = ["id", "vehicle", "vehicle_name", "reservation", "found_at", "area", "description",
                            "created_at"]
        extra_kwargs = {"estimated_cost": {"min_value": Decimal("0")}}


def _stage_open(r: Reservation, stage: str) -> bool:
    """Evidence can only be added close to the event it documents."""
    if stage == "handover":
        if r.status in (R.CONFIRMED, R.AWAITING_COLLECTION):
            return True
        h = VehicleHandover.objects.filter(reservation=r).first()
        return bool(h and r.status == R.ACTIVE and timezone.now() - h.created_at <= EDIT_WINDOW)
    return r.status in (R.ACTIVE, R.RETURN_PENDING, R.RETURNED)


class PhotoView(APIView):
    permission_classes = BASE
    parser_classes = [MultiPartParser]

    def get(self, request, reservation_id):
        r = _reservation_for(request.user, reservation_id)
        return Response(PhotoSerializer(r.photos.all(), many=True).data)

    def post(self, request, reservation_id):
        _staff(request.user)
        r = _reservation_for(request.user, reservation_id, "handover.process")
        stage, file = request.data.get("stage"), request.FILES.get("file")
        if stage not in InspectionPhoto.Stage.values:
            _bad("stage must be 'handover' or 'return'.")
        if file is None:
            _bad("Attach a photo.")
        if not _stage_open(r, stage):
            _bad(f"Photos for the {stage} stage can no longer be added.")
        if r.photos.filter(stage=stage).count() >= InspectionPhoto.MAX_PER_STAGE:
            _bad("Photo limit reached for this stage.")
        try:
            public_id, fmt = storage.upload_private_image(file, tenant=r.tenant, area=f"inspections/{r.pk}")
        except storage.UploadError as exc:
            _bad(exc)
        photo = InspectionPhoto.objects.create(tenant=r.tenant, reservation=r, stage=stage, public_id=public_id,
                                               file_format=fmt, caption=str(request.data.get("caption", ""))[:200],
                                               uploaded_by=request.user)
        audit.record("inspection.photo_added", request=request, tenant=r.tenant, resource=photo,
                     metadata={"stage": stage, "reservation": r.reference})
        return Response(PhotoSerializer(photo).data, status=status.HTTP_201_CREATED)


class PhotoUrlView(APIView):
    permission_classes = BASE

    def get(self, request, reservation_id, photo_id):
        r = _reservation_for(request.user, reservation_id)
        photo = get_object_or_404(r.photos.all(), pk=photo_id)
        try:
            url = storage.signed_url(photo.public_id, photo.file_format, expires_in=URL_TTL)
        except storage.UploadError as exc:
            _bad(exc)
        return Response({"url": url, "expires_in": URL_TTL})


class ComparisonView(APIView):
    """Before-and-after condition of the vehicle for one rental."""

    permission_classes = BASE

    def get(self, request, reservation_id):
        r = _reservation_for(request.user, reservation_id)
        h = VehicleHandover.objects.filter(reservation=r).first()
        x = VehicleReturn.objects.filter(reservation=r).first()
        photos = PhotoSerializer(r.photos.all(), many=True).data
        side = lambda rec, stage: None if rec is None else {  # noqa: E731
            "mileage_km": rec.mileage_km, "fuel_level": rec.fuel_level,
            "photos": [p for p in photos if p["stage"] == stage]}
        return Response({
            "handover": side(h, "handover"), "return": side(x, "return"),
            "distance_km": (x.mileage_km - h.mileage_km) if h and x else None,
            "existing_damage": h.existing_damage if h else [], "new_damage": x.new_damage if x else [],
            "damage_records": DamageSerializer(r.damages.select_related("vehicle"), many=True).data,
            "photos": photos,
        })


class DamageListView(APIView):
    permission_classes = BASE

    def get(self, request):
        _staff(request.user, "vehicles.view")
        qs = DamageRecord.objects.filter(tenant=request.user.tenant).select_related("vehicle")
        if request.user.is_branch_restricted:
            qs = qs.filter(vehicle__branch_id=request.user.branch_id)
        if request.query_params.get("status") in DamageRecord.Status.values:
            qs = qs.filter(status=request.query_params["status"])
        return Response(DamageSerializer(qs[:200], many=True).data)


class DamageDetailView(APIView):
    permission_classes = BASE

    def patch(self, request, damage_id):
        _staff(request.user, "maintenance.manage")
        qs = DamageRecord.objects.filter(tenant=request.user.tenant)
        if request.user.is_branch_restricted:
            qs = qs.filter(vehicle__branch_id=request.user.branch_id)
        damage = get_object_or_404(qs, pk=damage_id)
        before = dict(DamageSerializer(damage).data)
        data = DamageSerializer(damage, data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        data.save()
        audit.record("damage.updated", request=request, resource=damage, before=before, after=dict(data.data))
        return Response(data.data)


class EntrySerializer(serializers.ModelSerializer):
    disputes = serializers.SerializerMethodField()
    reversed = serializers.SerializerMethodField()

    class Meta:
        model = DepositEntry
        fields = ["id", "entry_type", "amount", "reason", "applied_to_charges", "evidence", "damage", "created_at",
                  "disputes", "reversed"]

    def get_disputes(self, obj):
        return [{"id": str(d.pk), "status": d.status, "message": d.message, "resolution": d.resolution}
                for d in obj.disputes.all()]

    def get_reversed(self, obj):
        return hasattr(obj, "reversed_by")


def _statement(r):
    r.refresh_from_db()  # a deduction may have just changed the balance
    entries = r.deposit_entries.prefetch_related("disputes").select_related("reversed_by")
    t = deposits.totals(r)
    return {"reservation": r.reference, "currency": r.currency, "required": str(r.deposit_amount),
            **{k: str(v) for k, v in t.items()}, "available": str(deposits.available(r)),
            "outstanding_charges": str(max(r.total_amount + r.extra_charges - r.amount_paid, Decimal("0"))),
            "entries": EntrySerializer(entries, many=True).data}


class DepositView(APIView):
    permission_classes = BASE

    def get(self, request, reservation_id):
        return Response(_statement(_reservation_for(request.user, reservation_id, "payments.view")))


class _Amount(serializers.Serializer):
    amount = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("0.01"))
    reason = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")
    evidence = serializers.ListField(child=serializers.UUIDField(), required=False, default=list, max_length=20)
    damage = serializers.UUIDField(required=False, allow_null=True, default=None)
    apply_to_charges = serializers.BooleanField(required=False, default=False)


class DeductionView(APIView):
    permission_classes = BASE

    def post(self, request, reservation_id):
        r = _reservation_for(request.user, reservation_id, "deposits.manage")
        _staff(request.user, "deposits.manage")
        data = _Amount(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        try:
            deposits.deduct(request=request, actor=request.user, reservation=r, amount=v["amount"], reason=v["reason"],
                            evidence=v["evidence"], damage_id=v["damage"], apply_to_charges=v["apply_to_charges"])
        except deposits.DepositError as exc:
            _bad(exc)
        return Response(_statement(r), status=status.HTTP_201_CREATED)


class ReleaseView(APIView):
    permission_classes = BASE

    def post(self, request, reservation_id):
        _staff(request.user, "deposits.manage")
        r = _reservation_for(request.user, reservation_id, "deposits.manage")
        data = _Amount(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            refunds = deposits.release(request=request, actor=request.user, reservation=r,
                                       amount=data.validated_data["amount"], reason=data.validated_data["reason"])
        except deposits.DepositError as exc:
            _bad(exc)
        return Response({"refunds": [{"id": str(x.pk), "amount": str(x.amount), "status": x.status} for x in refunds],
                         "detail": "Deposit refund requested. Approve and process it under refunds."},
                        status=status.HTTP_201_CREATED)


class DisputeCreateView(APIView):
    permission_classes = BASE

    def post(self, request, entry_id):
        if request.user.role != Role.CUSTOMER:
            raise PermissionDenied("Only the customer can dispute a deduction.")
        entry = get_object_or_404(DepositEntry.objects.filter(reservation__customer=request.user,
                                                              tenant=request.user.tenant), pk=entry_id)
        try:
            d = deposits.raise_dispute(request=request, customer=request.user, entry=entry,
                                       message=str(request.data.get("message", "")))
        except deposits.DepositError as exc:
            _bad(exc)
        return Response({"id": str(d.pk), "status": d.status}, status=status.HTTP_201_CREATED)


class DisputeListView(APIView):
    permission_classes = BASE

    def get(self, request):
        _staff(request.user, "deposits.manage")
        scoped = _scoped_reservations(request.user, "pickup_branch_id", "return_branch_id")
        qs = DepositDispute.objects.filter(tenant=request.user.tenant, entry__reservation__in=scoped
                                           ).select_related("entry__reservation", "customer")[:100]
        return Response([{"id": str(d.pk), "status": d.status, "message": d.message, "customer": d.customer.full_name,
                          "reservation": str(d.entry.reservation_id), "reference": d.entry.reservation.reference,
                          "amount": str(d.entry.amount), "reason": d.entry.reason} for d in qs])


class DisputeResolveView(APIView):
    permission_classes = BASE

    def post(self, request, dispute_id):
        _staff(request.user, "deposits.manage")
        scoped = _scoped_reservations(request.user, "pickup_branch_id", "return_branch_id")
        d = get_object_or_404(DepositDispute.objects.filter(tenant=request.user.tenant, entry__reservation__in=scoped),
                              pk=dispute_id)
        uphold = request.data.get("uphold")
        if not isinstance(uphold, bool):
            _bad("uphold must be true or false.")
        try:
            d = deposits.resolve_dispute(request=request, actor=request.user, dispute=d, uphold=uphold,
                                         resolution=str(request.data.get("resolution", "")))
        except deposits.DepositError as exc:
            _bad(exc)
        return Response({"id": str(d.pk), "status": d.status})


urlpatterns = [
    path("inspections/<uuid:reservation_id>/photos/", PhotoView.as_view(), name="inspection-photos"),
    path("inspections/<uuid:reservation_id>/photos/<uuid:photo_id>/url/", PhotoUrlView.as_view(), name="inspection-photo-url"),
    path("inspections/<uuid:reservation_id>/comparison/", ComparisonView.as_view(), name="inspection-comparison"),
    path("damages/", DamageListView.as_view(), name="damage-list"),
    path("damages/<uuid:damage_id>/", DamageDetailView.as_view(), name="damage-detail"),
    path("deposits/disputes/", DisputeListView.as_view(), name="dispute-list"),
    path("deposits/disputes/<uuid:dispute_id>/resolve/", DisputeResolveView.as_view(), name="dispute-resolve"),
    path("deposits/entries/<uuid:entry_id>/dispute/", DisputeCreateView.as_view(), name="dispute-create"),
    path("deposits/<uuid:reservation_id>/", DepositView.as_view(), name="deposit-statement"),
    path("deposits/<uuid:reservation_id>/deductions/", DeductionView.as_view(), name="deposit-deduct"),
    path("deposits/<uuid:reservation_id>/release/", ReleaseView.as_view(), name="deposit-release"),
]
