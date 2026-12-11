"""Platform administrators' view of company data: search, correct, delete and restore across companies.

Every change needs a reason and is audited with before and after values. Deleting keeps a copy so the row can be
restored. Money records (payments, invoices, withdrawals, reservations) are deliberately not editable here.
"""
from django.core import serializers
from django.db import transaction
from django.db.models import ProtectedError, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import Role, User
from apps.audit import services as audit
from apps.branches.models import Branch
from apps.core.permissions import has_platform_perm, platform_perm
from apps.fleet.models import Vehicle
from apps.offerings.models import Service
from apps.reservations.models import Reservation

from .models import DeletedRecord, Tenant
from .views import PLATFORM_ONLY

REGISTRY = {
    "vehicles": {"model": Vehicle, "label": "Vehicles", "search": ["name", "registration_number", "manufacturer"],
                 "fields": ["name", "manufacturer", "model", "color", "description", "daily_rate", "weekly_rate",
                            "monthly_rate", "security_deposit", "status"]},
    "branches": {"model": Branch, "label": "Branches", "search": ["name", "code", "city"],
                 "fields": ["name", "address", "city", "phone", "email", "is_active"]},
    "services": {"model": Service, "label": "Services", "search": ["name", "description"],
                 "fields": ["name", "description", "price", "price_unit", "terms", "is_available", "is_active"]},
    # People and bookings: corrected, never deleted (deactivate a person instead; bookings carry money).
    "customers": {"model": User, "label": "Customers", "label_field": "full_name", "deletable": False,
                  "where": {"role": Role.CUSTOMER}, "search": ["full_name", "email", "phone"],
                  "fields": ["full_name", "phone", "is_active"]},
    "staff": {"model": User, "label": "Staff", "label_field": "full_name", "deletable": False,
              "where_not": {"role__in": [Role.CUSTOMER, Role.PLATFORM_ADMIN]}, "search": ["full_name", "email", "phone"],
              "fields": ["full_name", "phone", "is_active"]},
    "reservations": {"model": Reservation, "label": "Bookings", "label_field": "reference", "deletable": False,
                     "search": ["reference", "notes"], "fields": ["notes"]},
}


def _qs(spec):
    qs = spec["model"].objects.filter(**spec.get("where", {}))
    return qs.exclude(**spec["where_not"]) if "where_not" in spec else qs


def _spec(resource):
    if resource not in REGISTRY:
        raise ValidationError({"detail": "This kind of record cannot be managed here."})
    return REGISTRY[resource]


def _values(obj, fields):
    return {f: str(getattr(obj, f)) if getattr(obj, f) is not None else None for f in fields}


def _row(obj, spec):  # noqa
    return {"id": str(obj.pk), "label": str(getattr(obj, spec.get("label_field", "name"), obj.pk)), **_values(obj, spec["fields"])}


class _Base(APIView):
    permission_classes = [*PLATFORM_ONLY, platform_perm("data.manage")]


class GlobalDataView(_Base):
    """GET ?tenant=<id>&resource=vehicles&q=  -> that company's rows, or the registry when no resource is given."""

    def get(self, request):
        resource = request.query_params.get("resource")
        if not resource:
            return Response({"resources": {k: {"label": v["label"], "fields": v["fields"], "deletable": v.get("deletable", True)} for k, v in REGISTRY.items()}})
        spec = _spec(resource)
        tenant = get_object_or_404(Tenant, pk=request.query_params.get("tenant"))
        qs = _qs(spec).filter(tenant=tenant)
        q = request.query_params.get("q", "").strip()
        if q:
            cond = Q()
            for f in spec["search"]:
                cond |= Q(**{f"{f}__icontains": q})
            qs = qs.filter(cond)
        return Response({"results": [_row(o, spec) for o in qs.order_by("-created_at")[:100]],
                         "deleted": [{"id": str(d.pk), "label": d.label, "reason": d.reason, "deleted_at": d.deleted_at}
                                     for d in DeletedRecord.objects.filter(tenant=tenant, resource=resource, restored_at__isnull=True)[:50]]})


class GlobalRecordView(_Base):
    def patch(self, request, resource, pk):
        spec = _spec(resource)
        obj = get_object_or_404(_qs(spec), pk=pk)
        reason = str(request.data.get("reason", "")).strip()
        if len(reason) < 5:
            raise ValidationError({"reason": "Say why you are changing this record."})
        changes = {k: v for k, v in (request.data.get("changes") or {}).items() if k in spec["fields"]}
        if not changes:
            raise ValidationError({"detail": "Nothing to change."})
        before = _values(obj, spec["fields"])
        for k, v in changes.items():
            setattr(obj, k, None if v in ("", None) and obj._meta.get_field(k).null else v)
        try:
            obj.full_clean(exclude=[f.name for f in obj._meta.fields if f.name not in changes])
        except Exception as exc:  # Django ValidationError: show its messages
            raise ValidationError({"detail": getattr(exc, "message_dict", None) or str(exc)})
        obj.save(update_fields=list(changes))
        obj.refresh_from_db()
        audit.record("platform.data_edited", request=request, tenant=obj.tenant, resource=obj,
                     before=before, after=_values(obj, spec["fields"]), metadata={"reason": reason, "kind": resource})
        return Response(_row(obj, spec))

    def delete(self, request, resource, pk):
        if not has_platform_perm(request.user, "companies.delete"):
            raise PermissionDenied("Your platform role does not allow deleting records.")
        spec = _spec(resource)
        if spec.get("deletable") is False:
            raise ValidationError({"detail": "This kind of record is never deleted here. Deactivate the person instead."})
        obj = get_object_or_404(_qs(spec), pk=pk)
        reason = str(request.data.get("reason", "")).strip()
        if len(reason) < 5:
            raise ValidationError({"reason": "Say why you are deleting this record."})
        snapshot = serializers.serialize("json", [obj])
        label = str(getattr(obj, spec.get("label_field", "name"), obj.pk))
        tenant = obj.tenant
        try:
            with transaction.atomic():
                obj.delete()
        except ProtectedError:
            return Response({"detail": "This record is used by bookings or other records and cannot be deleted. "
                                       "Mark it inactive instead."}, status=409)
        d = DeletedRecord.objects.create(tenant=tenant, resource=resource, record_id=str(pk), label=label, snapshot=snapshot,
                                         reason=reason[:500], deleted_by=request.user)
        audit.record("platform.data_deleted", request=request, tenant=tenant, resource=d,
                     metadata={"reason": reason, "kind": resource, "label": label})
        return Response(status=204)


class GlobalRestoreView(_Base):
    def post(self, request, deleted_id):
        d = get_object_or_404(DeletedRecord, pk=deleted_id, restored_at__isnull=True)
        try:
            with transaction.atomic():
                for obj in serializers.deserialize("json", d.snapshot):
                    obj.save()
        except Exception:
            return Response({"detail": "It cannot be restored because something it depends on is gone or its name is "
                                       "now used by another record."}, status=409)
        d.restored_at = timezone.now()
        d.save(update_fields=["restored_at"])
        audit.record("platform.data_restored", request=request, tenant=d.tenant, resource=d,
                     metadata={"kind": d.resource, "label": d.label})
        return Response({"restored": d.label})
