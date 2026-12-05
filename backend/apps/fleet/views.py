from decimal import Decimal, InvalidOperation

from django.db import transaction
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import MethodNotAllowed, PermissionDenied, ValidationError
from rest_framework.generics import RetrieveAPIView, get_object_or_404
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.audit import services as audit
from apps.billing import limits
from apps.core import storage
from apps.core.permissions import CustomerEmailVerified, PasswordChangeNotRequired, PermissionRequired, TenantScopedMixin
from apps.tenants.models import Tenant

from . import services
from .models import Vehicle, VehicleBlock, VehicleCategory, VehicleImage
from .serializers import (BlockInputSerializer, BlockSerializer, CategorySerializer, ImageSerializer,
                          PublicVehicleSerializer,
                          TransferInputSerializer, VehicleSerializer)

BASE_PERMS = [IsAuthenticated, PasswordChangeNotRequired, CustomerEmailVerified, PermissionRequired]


def _int(value, name):
    try:
        return int(value) if value not in (None, "") else None
    except ValueError:
        raise ValidationError({name: "Must be a whole number."})


def _dec(value, name):
    try:
        return Decimal(value) if value not in (None, "") else None
    except InvalidOperation:
        raise ValidationError({name: "Must be a number."})


def _period(params, tenant):
    """Optional pickup/return window from query params -> (start, end) in UTC, or (None, None)."""
    pickup, ret = params.get("pickup"), params.get("return")
    if not pickup and not ret:
        return None, None
    if not (pickup and ret):
        raise ValidationError({"detail": "Provide both pickup and return."})
    try:
        start, end = services.parse_moment(pickup, tenant), services.parse_moment(ret, tenant)
        services.validate_period(start, end)
    except services.PeriodError as exc:
        raise ValidationError({"detail": str(exc)})
    return start, end


def _filters(params):
    return dict(
        category=params.get("category") or None, transmission=params.get("transmission") or None,
        fuel_type=params.get("fuel_type") or None, min_seats=_int(params.get("min_seats"), "min_seats"),
        min_price=_dec(params.get("min_price"), "min_price"), max_price=_dec(params.get("max_price"), "max_price"),
        text=params.get("q") or None,
    )


class CategoryViewSet(TenantScopedMixin, viewsets.ModelViewSet):
    queryset = VehicleCategory.objects.all()
    serializer_class = CategorySerializer
    branch_field = None
    permission_classes = BASE_PERMS
    permission_map = {"list": "vehicles.view", "retrieve": "vehicles.view", "create": "vehicles.manage",
                      "partial_update": "vehicles.manage", "update": "vehicles.manage"}
    http_method_names = ["get", "post", "patch", "head", "options"]  # retire with is_active=false


class VehicleViewSet(TenantScopedMixin, viewsets.ModelViewSet):
    """Fleet management. Branch-restricted staff only see and create vehicles of their own branch."""

    queryset = Vehicle.objects.select_related("category", "branch").prefetch_related("images")
    serializer_class = VehicleSerializer
    permission_classes = BASE_PERMS
    permission_map = {"list": "vehicles.view", "retrieve": "vehicles.view", "create": "vehicles.manage",
                      "partial_update": "vehicles.manage", "set_status": "vehicles.manage",
                      "transfer": "vehicles.manage", "blocks": "vehicles.view", "add_block": "vehicles.manage",
                      "release_block": "vehicles.manage", "destroy": "vehicles.manage", "add_image": "vehicles.manage",
                      "remove_image": "vehicles.manage", "primary_image": "vehicles.manage"}
    filterset_fields = ["category", "branch", "status", "transmission", "fuel_type"]
    search_fields = ["name", "registration_number", "manufacturer", "model"]
    # DELETE is only for the image sub-resource; vehicles are retired with status=inactive, never deleted.
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def destroy(self, request, *args, **kwargs):
        raise MethodNotAllowed("DELETE", detail="Vehicles cannot be deleted; set the status to inactive.")

    def perform_create(self, serializer):
        with transaction.atomic():
            if self.request.user.tenant:
                limits.require_room(self.request.user.tenant, "vehicles")
            super().perform_create(serializer)
        audit.record("vehicle.created", request=self.request, resource=serializer.instance,
                     branch=serializer.instance.branch)

    def perform_update(self, serializer):
        before = dict(VehicleSerializer(serializer.instance, context=self.get_serializer_context()).data)
        serializer.save()
        audit.record("vehicle.updated", request=self.request, resource=serializer.instance,
                     branch=serializer.instance.branch, before=before, after=dict(serializer.data))

    @action(detail=True, methods=["post"], url_path="set-status")
    def set_status(self, request, pk=None):
        vehicle = self.get_object()
        new = request.data.get("status")
        if new not in [s.value for s in Vehicle.MANUAL_STATUSES]:
            raise ValidationError({"status": f"Allowed values: {[s.value for s in Vehicle.MANUAL_STATUSES]}. "
                                             "Other statuses are set by the booking workflow."})
        if vehicle.status in (Vehicle.Status.RENTED, Vehicle.Status.RESERVED, Vehicle.Status.PENDING_CONFIRMATION):
            raise ValidationError({"status": "This vehicle is part of a reservation or rental; finish that first."})
        old = vehicle.status
        vehicle.status = new
        with transaction.atomic():
            if old == Vehicle.Status.INACTIVE and new != old:  # bringing a retired vehicle back counts again
                limits.require_room(vehicle.tenant, "vehicles")
            vehicle.save(update_fields=["status", "updated_at"])
        audit.record("vehicle.status_changed", request=request, resource=vehicle, branch=vehicle.branch,
                     before={"status": old}, after={"status": new})
        return Response(self.get_serializer(vehicle).data)

    @action(detail=True, methods=["post"])
    def transfer(self, request, pk=None):
        if request.user.is_branch_restricted:
            raise PermissionDenied("Only company-wide roles can transfer vehicles between branches.")
        vehicle = self.get_object()
        data = TransferInputSerializer(data=request.data, context=self.get_serializer_context())
        data.is_valid(raise_exception=True)
        try:
            services.transfer_vehicle(request=request, vehicle=vehicle, to_branch=data.validated_data["to_branch"],
                                      note=data.validated_data["note"])
        except services.ConflictError as exc:
            return Response({"error": {"code": "conflict", "message": str(exc), "details": None}},
                            status=status.HTTP_409_CONFLICT)
        vehicle.refresh_from_db()
        return Response(self.get_serializer(vehicle).data)

    @action(detail=True, methods=["get"], url_path="blocks", url_name="blocks")
    def blocks(self, request, pk=None):
        vehicle = self.get_object()
        rows = vehicle.blocks.filter(released_at__isnull=True).order_by("start_at")
        return Response(BlockSerializer(rows, many=True).data)

    @blocks.mapping.post
    def add_block(self, request, pk=None):
        vehicle = self.get_object()
        data = BlockInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            tenant = vehicle.tenant
            start = services.parse_moment(data.validated_data["start_at"], tenant)
            end = services.parse_moment(data.validated_data["end_at"], tenant)
            block = services.create_block(tenant=tenant, vehicle_id=vehicle.pk, start=start, end=end,
                                          kind=data.validated_data["kind"], note=data.validated_data["note"],
                                          created_by=request.user)
        except services.PeriodError as exc:
            raise ValidationError({"detail": str(exc)})
        except services.ConflictError as exc:
            return Response({"error": {"code": "conflict", "message": str(exc), "details": None}},
                            status=status.HTTP_409_CONFLICT)
        audit.record("vehicle.block_created", request=request, resource=vehicle, branch=vehicle.branch,
                     metadata={"block": str(block.pk), "kind": block.kind})
        return Response(BlockSerializer(block).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path=r"blocks/(?P<block_id>[0-9a-f-]{36})/release")
    def release_block(self, request, pk=None, block_id=None):
        vehicle = self.get_object()
        block = get_object_or_404(vehicle.blocks.all(), pk=block_id)
        if block.kind not in (VehicleBlock.Kind.MAINTENANCE, VehicleBlock.Kind.OTHER):
            raise ValidationError({"detail": "Reservation blocks are released by cancelling the reservation."})
        services.release_block(block=block)
        audit.record("vehicle.block_released", request=request, resource=vehicle, branch=vehicle.branch,
                     metadata={"block": str(block.pk)})
        return Response(BlockSerializer(block).data)


    @action(detail=True, methods=["post"], url_path="images", parser_classes=[MultiPartParser])
    def add_image(self, request, pk=None):
        vehicle = self.get_object()
        file = request.FILES.get("file")
        kind = request.data.get("kind", VehicleImage.Kind.EXTERIOR)
        if file is None:
            raise ValidationError({"file": "Attach an image file."})
        if kind not in VehicleImage.Kind.values:
            raise ValidationError({"kind": f"Allowed values: {VehicleImage.Kind.values}"})
        if vehicle.images.count() >= VehicleImage.MAX_PER_VEHICLE:
            raise ValidationError({"detail": f"A vehicle can have at most {VehicleImage.MAX_PER_VEHICLE} images."})
        try:
            public_id, url = storage.upload_image(file, tenant=vehicle.tenant, area=f"vehicles/{vehicle.pk}")
        except storage.UploadError as exc:
            raise ValidationError({"file": str(exc)})
        image = VehicleImage.objects.create(
            tenant=vehicle.tenant, vehicle=vehicle, kind=kind, public_id=public_id, url=url,
            is_primary=not vehicle.images.exists(), sort_order=vehicle.images.count())
        audit.record("vehicle.image_added", request=request, resource=vehicle, branch=vehicle.branch,
                     metadata={"image": str(image.pk)})
        return Response(ImageSerializer(image).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["delete"], url_path=r"images/(?P<image_id>[0-9a-f-]{36})")
    def remove_image(self, request, pk=None, image_id=None):
        vehicle = self.get_object()
        image = get_object_or_404(vehicle.images.all(), pk=image_id)
        was_primary, public_id = image.is_primary, image.public_id
        image.delete()
        storage.delete_asset(public_id)
        if was_primary:
            nxt = VehicleImage.objects.filter(vehicle=vehicle).first()  # fresh query: `vehicle.images` is prefetched
            if nxt:
                VehicleImage.objects.filter(pk=nxt.pk).update(is_primary=True)
        audit.record("vehicle.image_removed", request=request, resource=vehicle, branch=vehicle.branch)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=["post"], url_path=r"images/(?P<image_id>[0-9a-f-]{36})/primary")
    def primary_image(self, request, pk=None, image_id=None):
        vehicle = self.get_object()
        image = get_object_or_404(vehicle.images.all(), pk=image_id)
        with transaction.atomic():
            vehicle.images.filter(is_primary=True).update(is_primary=False)
            VehicleImage.objects.filter(pk=image.pk).update(is_primary=True)
        return Response(ImageSerializer(vehicle.images.all(), many=True).data)


class StaffAvailabilityView(APIView):
    """Vehicles a staff member can book for a period (cashiers/agents: own branch only)."""

    permission_classes = BASE_PERMS
    required_permission = "vehicles.view"

    def get(self, request):
        user = request.user
        if user.tenant is None:
            raise PermissionDenied("Platform administrators do not search company fleets.")
        start, end = _period(request.query_params, user.tenant)
        branch = user.branch_id if user.is_branch_restricted else (request.query_params.get("branch") or None)
        qs = services.search_available(user.tenant, start, end, branch=branch, **_filters(request.query_params))
        return Response(VehicleSerializer(qs[:200], many=True, context={"request": request}).data)


class PublicVehicleList(APIView):
    """Public search for a company website. Only genuinely available vehicles are returned."""

    permission_classes = [AllowAny]
    authentication_classes: list = []

    def get(self, request, slug):
        tenant = get_object_or_404(Tenant.objects.select_related("settings"), slug=slug,
                                   status__in=Tenant.LIVE_STATUSES)
        start, end = _period(request.query_params, tenant)
        qs = services.search_available(tenant, start, end, branch=request.query_params.get("pickup_branch") or None,
                                       **_filters(request.query_params))
        from rest_framework.pagination import PageNumberPagination
        paginator = PageNumberPagination()
        paginator.page_size = 24
        page = paginator.paginate_queryset(qs.order_by("daily_rate", "name"), request)
        return paginator.get_paginated_response(PublicVehicleSerializer(page, many=True).data)


class PublicVehicleDetail(RetrieveAPIView):
    permission_classes = [AllowAny]
    authentication_classes: list = []
    serializer_class = PublicVehicleSerializer

    def get_object(self):
        tenant = get_object_or_404(Tenant, slug=self.kwargs["slug"], status__in=Tenant.LIVE_STATUSES)
        return get_object_or_404(services.search_available(tenant), pk=self.kwargs["pk"])


class PublicCategoryList(APIView):
    permission_classes = [AllowAny]
    authentication_classes: list = []

    def get(self, request, slug):
        tenant = get_object_or_404(Tenant, slug=slug, status__in=Tenant.LIVE_STATUSES)
        rows = VehicleCategory.objects.for_tenant(tenant).filter(is_active=True).values("id", "name")
        return Response(list(rows))
