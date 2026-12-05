from datetime import date

from django.db import IntegrityError
from django.db.models import Count, Q
from django.utils import timezone
from rest_framework import mixins, status, viewsets
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.generics import get_object_or_404
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts import services as account_services
from apps.accounts.models import EmailCode, Role, User
from apps.audit import services as audit
from apps.core import storage
from apps.core.email import send_templated
from apps.core.permissions import CustomerEmailVerified, PasswordChangeNotRequired, PermissionRequired
from apps.fleet import services as fleet_services
from apps.fleet.models import Vehicle

from .models import CustomerDocument, CustomerProfile, SavedVehicle
from .serializers import (CustomerListSerializer, DocumentSerializer, ProfileSerializer, SavedVehicleSerializer,
                          StaffCustomerCreateSerializer)

MAX_DOCUMENTS = 20
URL_TTL_SECONDS = 120


class IsCustomer(BasePermission):
    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and request.user.role == Role.CUSTOMER)


SELF_PERMS = [IsAuthenticated, PasswordChangeNotRequired, CustomerEmailVerified, IsCustomer]
STAFF_PERMS = [IsAuthenticated, PasswordChangeNotRequired, CustomerEmailVerified, PermissionRequired]


def _profile(user) -> CustomerProfile:
    profile, _ = CustomerProfile.objects.get_or_create(user=user, defaults={"tenant": user.tenant})
    return profile


def _upload_document(*, owner: User, request) -> CustomerDocument:
    file = request.FILES.get("file")
    doc_type = request.data.get("doc_type")
    if file is None:
        raise ValidationError({"file": "Attach an image of the document."})
    if doc_type not in CustomerDocument.Type.values:
        raise ValidationError({"doc_type": f"Allowed values: {CustomerDocument.Type.values}"})
    expiry = request.data.get("expiry_date") or None
    if expiry:
        try:
            expiry = date.fromisoformat(expiry)
        except ValueError:
            raise ValidationError({"expiry_date": "Use YYYY-MM-DD."})
        if expiry < date.today():
            raise ValidationError({"expiry_date": "This document has expired."})
    if owner.documents.count() >= MAX_DOCUMENTS:
        raise ValidationError({"detail": "Document limit reached."})
    try:
        public_id, fmt = storage.upload_private_image(file, tenant=owner.tenant, area=f"customers/{owner.pk}")
    except storage.UploadError as exc:
        raise ValidationError({"file": str(exc)})
    doc = CustomerDocument.objects.create(tenant=owner.tenant, user=owner, doc_type=doc_type, public_id=public_id,
                                          file_format=fmt, expiry_date=expiry)
    audit.record("customer.document_uploaded", request=request, tenant=owner.tenant, resource=doc,
                 metadata={"type": doc_type, "customer": str(owner.pk)})
    return doc


def _signed(doc: CustomerDocument) -> dict:
    try:
        return {"url": storage.signed_url(doc.public_id, doc.file_format, expires_in=URL_TTL_SECONDS),
                "expires_in": URL_TTL_SECONDS}
    except storage.UploadError as exc:
        raise ValidationError({"detail": str(exc)})


# ------------------------------------------------------------------ customer self-service
class MyProfileView(APIView):
    permission_classes = SELF_PERMS

    def _payload(self, user):
        return {"full_name": user.full_name, "email": user.email, "phone": user.phone, "address": user.address,
                "country": user.country, "driver": ProfileSerializer(_profile(user)).data}

    def get(self, request):
        return Response(self._payload(request.user))

    def patch(self, request):
        user = request.user
        serializer = ProfileSerializer(_profile(user), data=request.data.get("driver", {}), partial=True,
                                       context={"tenant": user.tenant})
        serializer.is_valid(raise_exception=True)
        try:
            serializer.save()
        except IntegrityError:
            raise ValidationError({"licence_number": "This licence number is already registered."})
        audit.record("customer.profile_updated", request=request, resource=user,
                     metadata={"fields": sorted(request.data.get("driver", {}).keys())})
        return Response(self._payload(user))


class MyDocumentViewSet(mixins.ListModelMixin, mixins.DestroyModelMixin, viewsets.GenericViewSet):
    permission_classes = SELF_PERMS
    serializer_class = DocumentSerializer

    def get_queryset(self):
        return CustomerDocument.objects.filter(user=self.request.user, tenant=self.request.user.tenant)

    def create(self, request):
        doc = _upload_document(owner=request.user, request=request)
        return Response(DocumentSerializer(doc).data, status=status.HTTP_201_CREATED)

    create.parser_classes = [MultiPartParser]  # type: ignore[attr-defined]

    def destroy(self, request, *args, **kwargs):
        doc = self.get_object()
        if doc.status == CustomerDocument.Status.VERIFIED:
            raise ValidationError({"detail": "Verified documents cannot be removed. Contact the company."})
        public_id = doc.public_id
        doc.delete()
        storage.delete_asset(public_id, private=True)
        return Response(status=status.HTTP_204_NO_CONTENT)

    def url(self, request, pk=None):
        return Response(_signed(self.get_object()))


class SavedVehicleViewSet(mixins.ListModelMixin, mixins.DestroyModelMixin, viewsets.GenericViewSet):
    permission_classes = SELF_PERMS
    serializer_class = SavedVehicleSerializer

    def get_queryset(self):
        return (SavedVehicle.objects.filter(user=self.request.user, tenant=self.request.user.tenant)
                .select_related("vehicle__category", "vehicle__branch").prefetch_related("vehicle__images"))

    def create(self, request):
        user = request.user
        vehicle = get_object_or_404(fleet_services.search_available(user.tenant), pk=request.data.get("vehicle"))
        saved, _ = SavedVehicle.objects.get_or_create(user=user, vehicle=vehicle, defaults={"tenant": user.tenant})
        return Response(SavedVehicleSerializer(saved).data, status=status.HTTP_201_CREATED)


# ------------------------------------------------------------------ staff
class CustomerViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Staff view of the company's customers (never other companies')."""

    permission_classes = STAFF_PERMS
    serializer_class = CustomerListSerializer
    required_permission = "customers.manage"
    filterset_fields = ["is_active", "is_email_verified"]

    def get_queryset(self):
        actor = self.request.user
        if actor.tenant is None:
            raise PermissionDenied("Platform administrators do not browse company customers.")
        qs = (User.objects.filter(tenant=actor.tenant, role=Role.CUSTOMER).select_related("customer_profile")
              .annotate(pending_documents=Count("documents", filter=Q(documents__status="pending")))
              .order_by("-created_at"))
        term = (self.request.query_params.get("q") or "").strip()
        if term:
            qs = qs.filter(Q(full_name__icontains=term) | Q(email__icontains=term) | Q(phone__icontains=term)
                           | Q(customer_profile__licence_number__icontains=term.upper()))
        return qs

    def create(self, request):
        """Register a walk-in customer. They set their own password with the emailed one-time code."""
        actor = request.user
        if actor.tenant is None:
            raise PermissionDenied("Platform administrators cannot register company customers.")
        data = StaffCustomerCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        if User.objects.filter(email=v["email"].lower(), tenant=actor.tenant).exists():
            raise ValidationError({"email": "This email address cannot be used."})
        user = account_services.create_customer(
            tenant=actor.tenant, email=v["email"].lower(), password=None, full_name=v["full_name"], phone=v["phone"],
            address=v["address"], country=v["country"], request=request, record_terms=False)
        code = account_services.issue_code(user, EmailCode.Purpose.PASSWORD_RESET)
        if code:
            send_templated(
                to=user.email, tenant=actor.tenant, subject=f"Your {actor.tenant.name} account", code=code,
                heading="Your account has been created",
                paragraphs=[f"{actor.tenant.name} created an account for you. To activate it, choose 'Forgot password' "
                            f"on the sign-in page and enter this code (valid {15} minutes).".replace("{15}", "15")],
                link=f"/rentals/{actor.tenant.slug}/forgot-password?step=code", link_label="Activate your account")
        audit.record("customer.registered_by_staff", request=request, tenant=actor.tenant, resource=user)
        return Response(CustomerListSerializer(self.get_queryset().get(pk=user.pk)).data,
                        status=status.HTTP_201_CREATED)


class CustomerDetailMixin:
    def _customer(self, request, customer_id):
        if request.user.tenant is None:
            raise PermissionDenied("Not available to platform administrators.")
        return get_object_or_404(User.objects.filter(tenant=request.user.tenant, role=Role.CUSTOMER), pk=customer_id)


class StaffCustomerDocuments(CustomerDetailMixin, APIView):
    permission_classes = STAFF_PERMS
    required_permission = "customers.manage"

    def get(self, request, customer_id):
        customer = self._customer(request, customer_id)
        docs = CustomerDocument.objects.filter(user=customer, tenant=request.user.tenant)
        return Response({"profile": ProfileSerializer(_profile(customer)).data,
                         "documents": DocumentSerializer(docs, many=True).data})


class StaffDocumentUrl(CustomerDetailMixin, APIView):
    permission_classes = STAFF_PERMS
    required_permission = "customers.manage"

    def get(self, request, customer_id, doc_id):
        customer = self._customer(request, customer_id)
        doc = get_object_or_404(CustomerDocument.objects.filter(user=customer, tenant=request.user.tenant), pk=doc_id)
        audit.record("customer.document_viewed", request=request, tenant=doc.tenant, resource=doc,
                     metadata={"customer": str(customer.pk)})  # every access to sensitive files is recorded
        return Response(_signed(doc))


class StaffDocumentReview(CustomerDetailMixin, APIView):
    permission_classes = STAFF_PERMS
    required_permission = "customers.manage"

    def post(self, request, customer_id, doc_id):
        customer = self._customer(request, customer_id)
        doc = get_object_or_404(CustomerDocument.objects.filter(user=customer, tenant=request.user.tenant), pk=doc_id)
        new = request.data.get("status")
        note = str(request.data.get("note", "")).strip()[:300]
        if new not in (CustomerDocument.Status.VERIFIED, CustomerDocument.Status.REJECTED):
            raise ValidationError({"status": "Use 'verified' or 'rejected'."})
        if new == CustomerDocument.Status.REJECTED and not note:
            raise ValidationError({"note": "Explain why the document was rejected."})
        old = doc.status
        doc.status, doc.review_note, doc.reviewed_by, doc.reviewed_at = new, note, request.user, timezone.now()
        doc.save(update_fields=["status", "review_note", "reviewed_by", "reviewed_at", "updated_at"])
        audit.record("customer.document_reviewed", request=request, tenant=doc.tenant, resource=doc,
                     before={"status": old}, after={"status": new})
        return Response(DocumentSerializer(doc).data)
