import io
import secrets
from datetime import date, timedelta
from decimal import Decimal

import qrcode
from django.conf import settings
from django.db import transaction
from django.db.models import F, Q
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.generics import get_object_or_404
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.accounts.models import Role, User
from apps.audit import services as audit
from apps.branches.models import Branch
from apps.core import storage
from apps.core.email import send_templated
from apps.core.permissions import CustomerEmailVerified, PasswordChangeNotRequired, PermissionRequired
from apps.fleet import services as fleet
from apps.fleet.models import Vehicle, VehicleCategory
from apps.fleet.serializers import PublicVehicleSerializer
from apps.reservations import services as reservation_services
from apps.reservations.models import Reservation
from apps.tenants.models import Tenant

from .models import CatalogueLink, RentalRequest, Service

BASE = [IsAuthenticated, PasswordChangeNotRequired, CustomerEmailVerified, PermissionRequired]
S = RentalRequest.Status
TRANSITIONS = {
    S.NEW: {S.REVIEWING, S.QUOTED, S.APPROVED, S.REJECTED},
    S.REVIEWING: {S.QUOTED, S.APPROVED, S.REJECTED},
    S.QUOTED: {S.QUOTED, S.APPROVED, S.REJECTED},
    S.APPROVED: {S.REJECTED},
    S.REJECTED: set(),
    S.CONVERTED: set(),
}


def _tenant_user(request):
    if request.user.tenant is None:
        raise PermissionDenied("Not available to platform administrators.")
    return request.user


def _bad(exc):
    raise ValidationError({"detail": str(exc)})


def _live_tenant(slug):
    return get_object_or_404(Tenant, slug=slug, status__in=Tenant.LIVE_STATUSES)


# ------------------------------------------------------------------ services
class ServiceSerializer(serializers.ModelSerializer):
    class Meta:
        model = Service
        fields = ["id", "name", "description", "price", "price_unit", "terms", "image_url", "is_available", "is_active"]
        read_only_fields = ["id", "image_url"]
        extra_kwargs = {"price": {"min_value": Decimal("0")}}

    def validate_name(self, value):
        qs = Service.objects.for_tenant(self.context["request"].user.tenant).filter(name__iexact=value.strip())
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("A service with this name already exists.")
        return value.strip()

    def validate(self, attrs):
        unit = attrs.get("price_unit", getattr(self.instance, "price_unit", Service.Unit.ON_REQUEST))
        price = attrs.get("price", getattr(self.instance, "price", None))
        if unit != Service.Unit.ON_REQUEST and price is None:
            raise serializers.ValidationError({"price": "Enter a price or choose 'Price on request'."})
        return attrs


class PublicServiceSerializer(serializers.ModelSerializer):
    class Meta:
        model = Service
        fields = ["id", "name", "description", "price", "price_unit", "terms", "image_url", "is_available"]


class ServiceViewSet(mixins.ListModelMixin, mixins.CreateModelMixin, mixins.UpdateModelMixin, viewsets.GenericViewSet):
    serializer_class = ServiceSerializer
    permission_classes = BASE
    permission_map = {"list": "reservations.view", "create": "services.manage", "partial_update": "services.manage",
                      "image": "services.manage"}
    http_method_names = ["get", "post", "patch", "head", "options"]

    def get_queryset(self):
        return Service.objects.for_tenant(_tenant_user(self.request).tenant)

    def perform_create(self, serializer):
        serializer.save(tenant=_tenant_user(self.request).tenant)
        audit.record("service.created", request=self.request, resource=serializer.instance)

    def perform_update(self, serializer):
        serializer.save()
        audit.record("service.updated", request=self.request, resource=serializer.instance)

    @action(detail=True, methods=["post"], parser_classes=[MultiPartParser])
    def image(self, request, pk=None):
        service = self.get_object()
        file = request.FILES.get("file")
        if file is None:
            _bad("Attach an image.")
        try:
            public_id, url = storage.upload_image(file, tenant=service.tenant, area=f"services/{service.pk}")
        except storage.UploadError as exc:
            _bad(exc)
        old = service.image_public_id
        service.image_public_id, service.image_url = public_id, url
        service.save(update_fields=["image_public_id", "image_url", "updated_at"])
        if old:
            storage.delete_asset(old)
        return Response(ServiceSerializer(service, context=self.get_serializer_context()).data)


class PublicServicesView(APIView):
    permission_classes = [AllowAny]
    authentication_classes: list = []

    def get(self, request, slug):
        rows = Service.objects.for_tenant(_live_tenant(slug)).filter(is_active=True)
        return Response(PublicServiceSerializer(rows, many=True).data)


# ------------------------------------------------------------------ enquiries
class EnquiryInput(serializers.Serializer):
    name = serializers.CharField(max_length=150, min_length=2)
    email = serializers.EmailField()
    phone = serializers.CharField(max_length=30, min_length=7)
    event_type = serializers.ChoiceField(choices=RentalRequest.EventType.choices)
    event_date = serializers.DateField()
    event_location = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    pickup_location = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    destination = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    passengers = serializers.IntegerField(min_value=1, max_value=500, required=False, allow_null=True, default=None)
    duration = serializers.CharField(max_length=60, required=False, allow_blank=True, default="")
    requirements = serializers.CharField(max_length=2000, required=False, allow_blank=True, default="")
    preferred_category = serializers.UUIDField(required=False, allow_null=True, default=None)
    vehicle = serializers.UUIDField(required=False, allow_null=True, default=None)
    service = serializers.UUIDField(required=False, allow_null=True, default=None)

    def validate_event_date(self, value):
        if value < date.today() or value > date.today() + timedelta(days=730):
            raise serializers.ValidationError("Choose a date from today up to two years ahead.")
        return value


def create_enquiry(request, tenant, *, source, branch=None) -> RentalRequest:
    data = EnquiryInput(data=request.data)
    data.is_valid(raise_exception=True)
    v = dict(data.validated_data)
    # every referenced record must belong to this company (and branch, for a branch catalogue)
    category = VehicleCategory.objects.for_tenant(tenant).filter(pk=v.pop("preferred_category")).first()
    service = Service.objects.for_tenant(tenant).filter(pk=v.pop("service"), is_active=True).first()
    vehicle_id = v.pop("vehicle")
    vehicle = None
    if vehicle_id:
        vehicle = fleet.search_available(tenant, branch=branch.pk if branch else None).filter(pk=vehicle_id).first()
        if vehicle is None:
            _bad("That vehicle is not in this catalogue.")
    enquiry = RentalRequest.objects.create(
        tenant=tenant, reference=f"REQ-{timezone.now():%y%m%d}-{secrets.token_hex(3).upper()}", source=source,
        preferred_category=category, service=service, vehicle=vehicle,
        branch=branch or (vehicle.branch if vehicle else None), **v)
    audit.record("enquiry.received", request=request, tenant=tenant, resource=enquiry, metadata={"source": source})
    if tenant.contact_email:
        send_templated(to=tenant.contact_email, tenant=tenant, subject=f"New rental enquiry {enquiry.reference}",
                       heading="A new enquiry is waiting",
                       paragraphs=[f"Reference {enquiry.reference} ({enquiry.get_event_type_display()}) for "
                                   f"{enquiry.event_date}. Sign in to review it."],
                       dedupe_key=f"enquiry:{enquiry.pk}")
    return enquiry


class _PublicEnquiry(APIView):
    permission_classes = [AllowAny]
    authentication_classes: list = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "enquiry"


class PublicEnquiryView(_PublicEnquiry):
    def post(self, request, slug):
        enquiry = create_enquiry(request, _live_tenant(slug), source=RentalRequest.Source.WEBSITE)
        return Response({"reference": enquiry.reference}, status=status.HTTP_201_CREATED)


def _live_link(token) -> CatalogueLink:
    return get_object_or_404(CatalogueLink.objects.select_related("tenant", "branch"), token=token, is_active=True,
                             tenant__status__in=Tenant.LIVE_STATUSES)


class CatalogueView(APIView):
    """What a QR code opens: available vehicles of the company or branch."""

    permission_classes = [AllowAny]
    authentication_classes: list = []

    def get(self, request, token):
        link = _live_link(token)
        CatalogueLink.objects.filter(pk=link.pk).update(visits=F("visits") + 1)
        t = link.tenant
        now = timezone.now()
        vehicles = fleet.search_available(t, now, now + timedelta(days=1), branch=link.branch_id)
        config = getattr(t, "settings", None)
        return Response({
            "company": {"name": t.name, "slug": t.slug, "primary_color": t.primary_color, "phone": t.contact_phone},
            "branch": link.branch.name if link.branch else None,
            "currency": config.currency if config else "",
            "vehicles": PublicVehicleSerializer(vehicles.order_by("daily_rate")[:100], many=True).data,
        })


class CatalogueEnquiryView(_PublicEnquiry):
    def post(self, request, token):
        link = _live_link(token)
        enquiry = create_enquiry(request, link.tenant, source=RentalRequest.Source.QR, branch=link.branch)
        return Response({"reference": enquiry.reference}, status=status.HTTP_201_CREATED)


class RequestSerializer(serializers.ModelSerializer):
    vehicle_name = serializers.CharField(source="vehicle.name", read_only=True, default=None)
    service_name = serializers.CharField(source="service.name", read_only=True, default=None)
    category_name = serializers.CharField(source="preferred_category.name", read_only=True, default=None)
    branch_name = serializers.CharField(source="branch.name", read_only=True, default=None)
    reservation_reference = serializers.CharField(source="reservation.reference", read_only=True, default=None)

    class Meta:
        model = RentalRequest
        fields = ["id", "reference", "source", "status", "name", "email", "phone", "event_type", "event_date",
                  "event_location", "pickup_location", "destination", "passengers", "duration", "requirements",
                  "category_name", "vehicle", "vehicle_name", "service_name", "branch_name", "quoted_amount",
                  "quote_note", "staff_note", "reservation_reference", "created_at"]


class RequestViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Branch-restricted staff see their branch's requests and unassigned ones, never another branch's."""

    serializer_class = RequestSerializer
    permission_classes = BASE
    permission_map = {"list": "reservations.view", "retrieve": "reservations.view", "decide": "reservations.manage",
                      "convert": "reservations.manage"}
    filterset_fields = ["status", "source"]

    def get_queryset(self):
        user = _tenant_user(self.request)
        qs = RentalRequest.objects.for_tenant(user.tenant).select_related(
            "vehicle", "service", "preferred_category", "branch", "reservation")
        if user.is_branch_restricted:
            qs = qs.filter(Q(branch_id=user.branch_id) | Q(branch__isnull=True))
        return qs

    @action(detail=True, methods=["post"])
    def decide(self, request, pk=None):
        """Move to reviewing / quoted / approved / rejected."""
        enquiry = self.get_object()
        new = request.data.get("status")
        note = str(request.data.get("note", "")).strip()[:1000]
        with transaction.atomic():
            enquiry = RentalRequest.objects.select_for_update().get(pk=enquiry.pk)
            if new not in TRANSITIONS.get(enquiry.status, set()):
                _bad(f"A request that is '{enquiry.status}' cannot become '{new}'.")
            old = enquiry.status
            if new == S.QUOTED:
                field = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("0.01"))
                try:
                    enquiry.quoted_amount = field.run_validation(request.data.get("amount"))
                except serializers.ValidationError as exc:
                    raise ValidationError({"amount": exc.detail})
                enquiry.quote_note = note
            elif new == S.REJECTED and not note:
                _bad("Give the reason for rejecting.")
            else:
                enquiry.staff_note = note or enquiry.staff_note
            enquiry.status, enquiry.handled_by = new, request.user
            enquiry.save()
        audit.record(f"enquiry.{new}", request=request, resource=enquiry, before={"status": old}, after={"status": new})
        if new in (S.QUOTED, S.REJECTED):
            config = getattr(enquiry.tenant, "settings", None)
            currency = config.currency if config else ""
            send_templated(
                to=enquiry.email, tenant=enquiry.tenant, subject=f"Your enquiry {enquiry.reference}",
                heading="Your quotation" if new == S.QUOTED else "About your enquiry",
                paragraphs=([f"Quoted amount: {currency} {enquiry.quoted_amount}", note or "Contact us to confirm."]
                            if new == S.QUOTED else ["We are unable to fulfil this request.", note]),
                dedupe_key=f"enquiry-{new}:{enquiry.pk}:{enquiry.quoted_amount}")
        return Response(RequestSerializer(self.get_queryset().get(pk=enquiry.pk)).data)

    @action(detail=True, methods=["post"])
    def convert(self, request, pk=None):
        """Turn an approved request into a normal reservation (same availability, licence and price checks)."""
        enquiry = self.get_object()
        if enquiry.status != S.APPROVED:
            _bad("Approve the request before converting it.")
        user = request.user
        tenant = Tenant.objects.select_related("settings").get(pk=user.tenant_id)
        customer = get_object_or_404(User.objects.filter(tenant=tenant, role=Role.CUSTOMER, is_active=True),
                                     email__iexact=str(request.data.get("customer_email") or enquiry.email))
        vehicles = Vehicle.objects.for_tenant(tenant)
        if user.is_branch_restricted:
            vehicles = vehicles.filter(branch_id=user.branch_id)
        vehicle = get_object_or_404(vehicles, pk=request.data.get("vehicle") or enquiry.vehicle_id)
        try:
            with transaction.atomic():
                locked = RentalRequest.objects.select_for_update().get(pk=enquiry.pk)
                if locked.status != S.APPROVED:
                    _bad("This request was already handled.")
                reservation, _ = reservation_services.create_reservation(
                    request=request, tenant=tenant, customer=customer, vehicle_id=vehicle.pk,
                    start=fleet.parse_moment(request.data.get("pickup"), tenant),
                    end=fleet.parse_moment(request.data.get("return"), tenant), extra_requests=[],
                    return_branch_id=request.data.get("return_branch") or vehicle.branch_id,
                    accept_terms=request.data.get("accept_terms"), created_by=user,
                    source=Reservation.Source.QR if locked.source == RentalRequest.Source.QR
                    else Reservation.Source.WALK_IN,
                    idempotency_key=f"req-{locked.pk.hex}"[:64], notes=f"From enquiry {locked.reference}")
                locked.status, locked.reservation, locked.handled_by = S.CONVERTED, reservation, user
                locked.save()
        except (reservation_services.ReservationError, fleet.PeriodError) as exc:
            _bad(exc)
        reservation_services.send_created_email(reservation)
        audit.record("enquiry.converted", request=request, resource=locked,
                     metadata={"reservation": reservation.reference})
        return Response(RequestSerializer(self.get_queryset().get(pk=enquiry.pk)).data, status=status.HTTP_201_CREATED)


# ------------------------------------------------------------------ QR codes
class LinkSerializer(serializers.ModelSerializer):
    branch_name = serializers.CharField(source="branch.name", read_only=True, default=None)
    url = serializers.SerializerMethodField()

    class Meta:
        model = CatalogueLink
        fields = ["id", "label", "branch", "branch_name", "is_active", "visits", "url"]
        read_only_fields = ["id", "visits"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        request = self.context.get("request")
        if request is not None:
            qs = Branch.objects.for_tenant(request.user.tenant)
            if request.user.is_branch_restricted:
                qs = qs.filter(pk=request.user.branch_id)
            self.fields["branch"].queryset = qs

    def get_url(self, obj):
        return catalogue_url(obj)


def catalogue_url(link: CatalogueLink) -> str:
    return f"{settings.FRONTEND_BASE_URL.rstrip('/')}/c/{link.token}"


class LinkViewSet(mixins.ListModelMixin, mixins.CreateModelMixin, mixins.UpdateModelMixin, viewsets.GenericViewSet):
    serializer_class = LinkSerializer
    permission_classes = BASE
    required_permission = "services.manage"
    http_method_names = ["get", "post", "patch", "head", "options"]

    def get_queryset(self):
        user = _tenant_user(self.request)
        qs = CatalogueLink.objects.for_tenant(user.tenant).select_related("branch")
        return qs.filter(branch_id=user.branch_id) if user.is_branch_restricted else qs

    def perform_create(self, serializer):
        user = _tenant_user(self.request)
        extra = {"branch": user.branch} if user.is_branch_restricted else {}
        serializer.save(tenant=user.tenant, **extra)
        audit.record("catalogue.created", request=self.request, resource=serializer.instance)

    def perform_update(self, serializer):
        if self.request.user.is_branch_restricted:
            serializer.save(branch=self.request.user.branch)
        else:
            serializer.save()
        audit.record("catalogue.updated", request=self.request, resource=serializer.instance)

    @action(detail=True, methods=["get"])
    def png(self, request, pk=None):
        link = self.get_object()
        image = qrcode.make(catalogue_url(link), box_size=12, border=4)
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        response = HttpResponse(buffer.getvalue(), content_type="image/png")
        response["Content-Disposition"] = 'attachment; filename="vehicle-catalogue-qr.png"'
        return response
