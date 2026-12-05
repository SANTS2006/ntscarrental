from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Q
from django.utils import timezone
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.generics import get_object_or_404
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import Role, User
from apps.audit import services as audit
from apps.branches.models import Branch
from apps.core import storage
from apps.core.permissions import CustomerEmailVerified, PasswordChangeNotRequired, PermissionRequired
from apps.fleet import services as fleet
from apps.fleet.models import Vehicle
from apps.rentals.models import DamageRecord

from . import services
from .models import Expense, FleetDocument, MaintenanceRecord, MaintenanceType

BASE = [IsAuthenticated, PasswordChangeNotRequired, CustomerEmailVerified, PermissionRequired]
URL_TTL = 120


def _tenant_user(request):
    if request.user.tenant is None:
        raise PermissionDenied("Not available to platform administrators.")
    return request.user


def _branch_of(user):
    """Branch filter for restricted roles (an unassigned restricted user sees nothing)."""
    return (user.branch_id or "00000000-0000-0000-0000-000000000000") if user.is_branch_restricted else None


def _vehicles(user):
    qs = Vehicle.objects.for_tenant(user.tenant)
    return qs.filter(branch_id=_branch_of(user)) if user.is_branch_restricted else qs


def _bad(exc):
    raise ValidationError({"detail": str(exc)})


class TypeSerializer(serializers.ModelSerializer):
    class Meta:
        model = MaintenanceType
        fields = ["id", "name", "is_active"]

    def validate_name(self, value):
        qs = MaintenanceType.objects.for_tenant(self.context["request"].user.tenant).filter(name__iexact=value.strip())
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("This type already exists.")
        return value.strip()


class TypeViewSet(mixins.ListModelMixin, mixins.CreateModelMixin, mixins.UpdateModelMixin, viewsets.GenericViewSet):
    serializer_class = TypeSerializer
    permission_classes = BASE
    permission_map = {"list": "maintenance.manage", "create": "branches.manage", "partial_update": "branches.manage"}
    http_method_names = ["get", "post", "patch", "head", "options"]
    pagination_class = None

    def get_queryset(self):
        user = _tenant_user(self.request)
        if self.action == "list":
            services.seed_default_types(user.tenant)
        return MaintenanceType.objects.for_tenant(user.tenant)

    def perform_create(self, serializer):
        serializer.save(tenant=_tenant_user(self.request).tenant)


class RecordSerializer(serializers.ModelSerializer):
    vehicle_name = serializers.CharField(source="vehicle.name", read_only=True)
    registration = serializers.CharField(source="vehicle.registration_number", read_only=True)
    type_name = serializers.CharField(source="maintenance_type.name", read_only=True)
    assigned_name = serializers.CharField(source="assigned_to.full_name", read_only=True, default=None)

    class Meta:
        model = MaintenanceRecord
        fields = ["id", "vehicle", "vehicle_name", "registration", "branch", "maintenance_type", "type_name",
                  "description", "service_provider", "status", "start_at", "end_at", "completed_at", "mileage_km",
                  "cost", "next_service_date", "next_service_mileage", "assigned_to", "assigned_name", "damage", "notes"]
        read_only_fields = fields


class RecordInput(serializers.Serializer):
    vehicle = serializers.UUIDField()
    maintenance_type = serializers.UUIDField()
    description = serializers.CharField(max_length=1000)
    service_provider = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    start_at = serializers.CharField()
    end_at = serializers.CharField()
    assigned_to = serializers.UUIDField(required=False, allow_null=True, default=None)
    damage = serializers.UUIDField(required=False, allow_null=True, default=None)
    cost = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("0"), required=False,
                                    allow_null=True, default=None)


class CompleteInput(serializers.Serializer):
    cost = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("0"), required=False,
                                    allow_null=True, default=None)
    mileage_km = serializers.IntegerField(min_value=0, max_value=10_000_000, required=False, allow_null=True, default=None)
    next_service_date = serializers.DateField(required=False, allow_null=True, default=None)
    next_service_mileage = serializers.IntegerField(min_value=0, required=False, allow_null=True, default=None)
    notes = serializers.CharField(max_length=2000, required=False, allow_blank=True, default="")


class MaintenanceViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Branch staff see their branch's jobs; mechanics only jobs assigned to them or unassigned."""

    serializer_class = RecordSerializer
    permission_classes = BASE
    required_permission = "maintenance.manage"
    filterset_fields = ["status", "vehicle"]

    def get_queryset(self):
        user = _tenant_user(self.request)
        qs = (MaintenanceRecord.objects.for_tenant(user.tenant)
              .select_related("vehicle", "maintenance_type", "assigned_to"))
        if user.is_branch_restricted:
            qs = qs.filter(branch_id=_branch_of(user))
        if user.role == Role.MECHANIC:
            qs = qs.filter(Q(assigned_to=user) | Q(assigned_to__isnull=True))
        return qs

    def create(self, request):
        user = _tenant_user(request)
        data = RecordInput(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        vehicle = get_object_or_404(_vehicles(user), pk=v["vehicle"])
        mtype = get_object_or_404(MaintenanceType.objects.for_tenant(user.tenant).filter(is_active=True),
                                  pk=v["maintenance_type"])
        assignee = None
        if v["assigned_to"]:
            assignee = get_object_or_404(User.objects.filter(tenant=user.tenant, is_active=True).exclude(
                role=Role.CUSTOMER), pk=v["assigned_to"])
        damage = get_object_or_404(DamageRecord.objects.filter(tenant=user.tenant, vehicle=vehicle),
                                   pk=v["damage"]) if v["damage"] else None
        try:
            record = services.schedule(request=request, actor=user, vehicle=vehicle, data={
                "maintenance_type": mtype, "description": v["description"], "service_provider": v["service_provider"],
                "start_at": fleet.parse_moment(v["start_at"], user.tenant),
                "end_at": fleet.parse_moment(v["end_at"], user.tenant), "assigned_to": assignee, "damage": damage,
                "cost": v["cost"]})
        except fleet.ConflictError as exc:
            return Response({"error": {"code": "conflict", "message": str(exc), "details": None}},
                            status=status.HTTP_409_CONFLICT)
        except (services.MaintenanceError, fleet.PeriodError) as exc:
            _bad(exc)
        return Response(RecordSerializer(record).data, status=status.HTTP_201_CREATED)

    def _run(self, fn, **kw):
        record = self.get_object()
        try:
            record = fn(request=self.request, actor=self.request.user, record=record, **kw)
        except services.MaintenanceError as exc:
            _bad(exc)
        return Response(RecordSerializer(self.get_queryset().get(pk=record.pk)).data)

    @action(detail=True, methods=["post"])
    def start(self, request, pk=None):
        return self._run(services.start)

    @action(detail=True, methods=["post"])
    def complete(self, request, pk=None):
        data = CompleteInput(data=request.data)
        data.is_valid(raise_exception=True)
        return self._run(services.complete, **data.validated_data)

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        return self._run(services.cancel)


class ExpenseSerializer(serializers.ModelSerializer):
    vehicle_name = serializers.CharField(source="vehicle.name", read_only=True, default=None)

    class Meta:
        model = Expense
        fields = ["id", "vehicle", "vehicle_name", "branch", "category", "amount", "currency", "expense_date",
                  "description", "vendor", "maintenance", "voided_at", "void_reason", "created_at"]
        read_only_fields = ["id", "vehicle_name", "currency", "maintenance", "voided_at", "void_reason", "created_at"]
        extra_kwargs = {"amount": {"min_value": Decimal("0.01")}}

    def validate_expense_date(self, value):
        if value > timezone.now().date() + timedelta(days=1):
            raise serializers.ValidationError("The expense date cannot be in the future.")
        return value


class ExpenseViewSet(mixins.ListModelMixin, mixins.CreateModelMixin, viewsets.GenericViewSet):
    serializer_class = ExpenseSerializer
    permission_classes = BASE
    required_permission = "expenses.manage"
    filterset_fields = ["category", "vehicle", "branch"]

    def get_queryset(self):
        user = _tenant_user(self.request)
        qs = Expense.objects.for_tenant(user.tenant).select_related("vehicle")
        return qs.filter(branch_id=_branch_of(user)) if user.is_branch_restricted else qs

    def perform_create(self, serializer):
        user = _tenant_user(self.request)
        vehicle = serializer.validated_data.get("vehicle")
        branch = serializer.validated_data.get("branch")
        if vehicle and not _vehicles(user).filter(pk=vehicle.pk).exists():
            raise ValidationError({"vehicle": "Unknown vehicle."})
        if branch and not Branch.objects.for_tenant(user.tenant).filter(pk=branch.pk).exists():
            raise ValidationError({"branch": "Unknown branch."})
        if user.is_branch_restricted:
            branch = user.branch
        elif vehicle and not branch:
            branch = vehicle.branch
        serializer.save(tenant=user.tenant, branch=branch, recorded_by=user, currency=services.currency_of(user.tenant))
        audit.record("expense.recorded", request=self.request, resource=serializer.instance, branch=branch,
                     metadata={"amount": str(serializer.instance.amount)})

    @action(detail=True, methods=["post"])
    def void(self, request, pk=None):
        expense = self.get_object()
        reason = str(request.data.get("reason", "")).strip()[:300]
        if expense.voided_at:
            _bad("This expense is already voided.")
        if not reason:
            raise ValidationError({"reason": "Explain why this expense is being voided."})
        expense.voided_at, expense.void_reason = timezone.now(), reason
        expense.save(update_fields=["voided_at", "void_reason", "updated_at"])
        audit.record("expense.voided", request=request, resource=expense, branch=expense.branch,
                     metadata={"reason": reason, "amount": str(expense.amount)})
        return Response(ExpenseSerializer(expense).data)


class DocumentSerializer(serializers.ModelSerializer):
    class Meta:
        model = FleetDocument
        fields = ["id", "vehicle", "maintenance", "doc_type", "expiry_date", "created_at"]


class VehicleDocumentView(APIView):
    permission_classes = BASE
    required_permission = "maintenance.manage"
    parser_classes = [MultiPartParser]

    def get(self, request, vehicle_id):
        vehicle = get_object_or_404(_vehicles(_tenant_user(request)), pk=vehicle_id)
        return Response(DocumentSerializer(vehicle.documents.all(), many=True).data)

    def post(self, request, vehicle_id):
        user = _tenant_user(request)
        vehicle = get_object_or_404(_vehicles(user), pk=vehicle_id)
        file, doc_type = request.FILES.get("file"), request.data.get("doc_type")
        if file is None:
            _bad("Attach an image of the document.")
        if doc_type not in FleetDocument.Type.values:
            raise ValidationError({"doc_type": f"Allowed values: {FleetDocument.Type.values}"})
        expiry = request.data.get("expiry_date") or None
        try:
            expiry = date.fromisoformat(expiry) if expiry else None
        except ValueError:
            raise ValidationError({"expiry_date": "Use YYYY-MM-DD."})
        job = None
        if request.data.get("maintenance"):
            job = get_object_or_404(MaintenanceRecord.objects.filter(vehicle=vehicle), pk=request.data["maintenance"])
        if vehicle.documents.count() >= 100:
            _bad("Document limit reached for this vehicle.")
        try:
            public_id, fmt = storage.upload_private_image(file, tenant=user.tenant, area=f"fleet/{vehicle.pk}")
        except storage.UploadError as exc:
            _bad(exc)
        doc = FleetDocument.objects.create(tenant=user.tenant, vehicle=vehicle, maintenance=job, doc_type=doc_type,
                                           public_id=public_id, file_format=fmt, expiry_date=expiry, uploaded_by=user)
        audit.record("fleet.document_uploaded", request=request, resource=doc, branch=vehicle.branch)
        return Response(DocumentSerializer(doc).data, status=status.HTTP_201_CREATED)


class DocumentUrlView(APIView):
    permission_classes = BASE
    required_permission = "maintenance.manage"

    def get(self, request, document_id):
        user = _tenant_user(request)
        doc = get_object_or_404(FleetDocument.objects.filter(vehicle__in=_vehicles(user)), pk=document_id)
        audit.record("fleet.document_viewed", request=request, resource=doc)
        try:
            return Response({"url": storage.signed_url(doc.public_id, doc.file_format, expires_in=URL_TTL),
                             "expires_in": URL_TTL})
        except storage.UploadError as exc:
            _bad(exc)


class ReminderView(APIView):
    permission_classes = BASE
    required_permission = "vehicles.view"

    def get(self, request):
        user = _tenant_user(request)
        try:
            days = min(max(int(request.query_params.get("days", 30)), 1), 365)
        except ValueError:
            raise ValidationError({"days": "Must be a number."})
        return Response(services.due_items(user.tenant, branch_id=_branch_of(user), within_days=days))


class ProfitabilityView(APIView):
    permission_classes = BASE
    required_permission = "reports.view"

    def get(self, request):
        user = _tenant_user(request)
        today = timezone.now().date()
        try:
            start = date.fromisoformat(request.query_params.get("from") or (today - timedelta(days=30)).isoformat())
            end = date.fromisoformat(request.query_params.get("to") or today.isoformat())
        except ValueError:
            raise ValidationError({"detail": "Use YYYY-MM-DD."})
        if end < start:
            raise ValidationError({"detail": "The end date is before the start date."})
        return Response({"from": start, "to": end, "currency": services.currency_of(user.tenant),
                         "vehicles": services.profitability(user.tenant, start=start, end=end, branch_id=_branch_of(user))})
