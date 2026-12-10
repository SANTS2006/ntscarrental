from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID

from django.http import HttpResponse
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.generics import get_object_or_404
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import Role
from apps.accounts.rbac import has_perm
from apps.audit import services as audit
from apps.branches.models import Branch
from apps.core.permissions import CustomerEmailVerified, PasswordChangeNotRequired, plan_feature
from apps.fleet.services import tenant_zone
from apps.payments import shifts
from apps.payments.models import CashierShift, Refund, ShiftEntry
from apps.reservations.models import Reservation

from . import export, library, metrics, schedules
from .models import ReportSchedule

BASE = [IsAuthenticated, PasswordChangeNotRequired, CustomerEmailVerified, plan_feature("reports")]


def _staff(request):
    user = request.user
    if user.role == Role.CUSTOMER or user.tenant is None:
        raise PermissionDenied("Not available.")
    return user


def _today(user) -> date:
    return timezone.now().astimezone(tenant_zone(user.tenant)).date()


REPORT_MAX_DAYS = 1830  # five years
DASHBOARD_MAX_DAYS = 400


def _period(request, user, max_days=DASHBOARD_MAX_DAYS):
    today = _today(user)
    try:
        start = date.fromisoformat(request.query_params.get("from") or (today - timedelta(days=29)).isoformat())
        end = date.fromisoformat(request.query_params.get("to") or today.isoformat())
    except ValueError:
        raise ValidationError({"detail": "Use YYYY-MM-DD."})
    if end < start or (end - start).days > max_days:
        raise ValidationError({"detail": f"Choose a period of at most {max_days} days."})
    return start, end


def _uuid(request, name):
    value = request.query_params.get(name)
    if not value:
        return None
    try:
        return str(UUID(value))
    except ValueError:
        raise ValidationError({name: "Invalid id."})


class DashboardView(APIView):
    """Role-appropriate dashboard. `?view=finance` for the accounting figures."""

    permission_classes = BASE

    def get(self, request):
        user = _staff(request)
        if user.role == Role.CASHIER:  # a cashier only ever gets their own figures
            return Response(metrics.cashier_dashboard(user, _today(user)))
        if not has_perm(user, "reports.view"):
            raise PermissionDenied("You do not have access to reports.")
        start, end = _period(request, user)
        if request.query_params.get("view") == "finance" or user.role == Role.ACCOUNTANT:
            return Response(metrics.finance_dashboard(user, start=start, end=end, branch_id=_uuid(request, "branch")))
        status_filter = request.query_params.get("status") or None
        if status_filter and status_filter not in Reservation.Status.values:
            raise ValidationError({"status": "Unknown status."})
        return Response(metrics.operations_dashboard(
            user, start=start, end=end, today=_today(user), branch_id=_uuid(request, "branch"),
            vehicle_id=_uuid(request, "vehicle"), status=status_filter,
            method=request.query_params.get("method") or None, employee_id=_uuid(request, "employee")))


class ShiftSerializer(serializers.ModelSerializer):
    cashier_name = serializers.CharField(source="cashier.full_name", read_only=True)
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    summary = serializers.SerializerMethodField()
    entries = serializers.SerializerMethodField()

    class Meta:
        model = CashierShift
        fields = ["id", "cashier", "cashier_name", "branch_name", "opened_at", "closed_at", "opening_balance",
                  "expected_cash", "actual_cash", "variance", "notes", "summary", "entries"]

    def get_summary(self, obj):
        return shifts.summary(obj)

    def get_entries(self, obj):
        return [{"type": e.entry_type, "amount": str(e.amount), "reason": e.reason,
                 "authorised_by": e.authorised_by.full_name, "at": e.created_at}
                for e in obj.entries.select_related("authorised_by")]


def _visible_shifts(user):
    """Cashiers: own shifts only. Others need reports.view and are branch-scoped when restricted."""
    qs = CashierShift.objects.filter(tenant=user.tenant).select_related("cashier", "branch")
    if user.role == Role.CASHIER:
        return qs.filter(cashier=user)
    if not (has_perm(user, "reports.view") or has_perm(user, "refunds.manage")):
        return qs.filter(cashier=user)
    if user.is_branch_restricted:
        return qs.filter(branch_id=user.branch_id) if user.branch_id else qs.none()
    return qs


def _money_field(value, name):
    field = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("0"))
    try:
        return field.run_validation(value)
    except serializers.ValidationError as exc:
        raise ValidationError({name: exc.detail})


class ShiftListView(APIView):
    permission_classes = BASE

    def get(self, request):
        user = _staff(request)
        return Response(ShiftSerializer(_visible_shifts(user)[:60], many=True).data)

    def post(self, request):
        user = _staff(request)
        if not has_perm(user, "payments.record"):
            raise PermissionDenied("You cannot take payments.")
        try:
            shift = shifts.open_shift(request=request, cashier=user,
                                      opening_balance=_money_field(request.data.get("opening_balance"), "opening_balance"))
        except shifts.ShiftError as exc:
            raise ValidationError({"detail": str(exc)})
        return Response(ShiftSerializer(shift).data, status=status.HTTP_201_CREATED)


class ShiftDetailView(APIView):
    permission_classes = BASE

    def get(self, request, shift_id):
        user = _staff(request)
        return Response(ShiftSerializer(get_object_or_404(_visible_shifts(user), pk=shift_id)).data)


class ShiftCloseView(APIView):
    permission_classes = BASE

    def post(self, request, shift_id):
        user = _staff(request)
        shift = get_object_or_404(CashierShift.objects.filter(tenant=user.tenant, cashier=user), pk=shift_id)
        try:
            shift = shifts.close_shift(request=request, shift=shift,
                                       actual_cash=_money_field(request.data.get("actual_cash"), "actual_cash"),
                                       notes=str(request.data.get("notes", "")))
        except shifts.ShiftError as exc:
            raise ValidationError({"detail": str(exc)})
        return Response(ShiftSerializer(shift).data)


class ShiftEntryView(APIView):
    permission_classes = BASE

    def post(self, request, shift_id):
        user = _staff(request)
        if not has_perm(user, "refunds.manage"):
            raise PermissionDenied("Only a manager can authorise drawer changes.")
        shift = get_object_or_404(_visible_shifts(user), pk=shift_id)
        entry_type = request.data.get("entry_type")
        if entry_type not in ShiftEntry.Type.values:
            raise ValidationError({"entry_type": f"Allowed values: {ShiftEntry.Type.values}"})
        refund = None
        if request.data.get("refund"):
            refund = get_object_or_404(Refund.objects.select_related("payment").filter(tenant=user.tenant),
                                       pk=request.data["refund"])
        amount = None if entry_type == ShiftEntry.Type.REFUND else _money_field(request.data.get("amount"), "amount")
        try:
            shifts.add_entry(request=request, actor=user, shift=shift, entry_type=entry_type, amount=amount,
                             reason=str(request.data.get("reason", "")), refund=refund)
        except shifts.ShiftError as exc:
            raise ValidationError({"detail": str(exc)})
        return Response(ShiftSerializer(shift).data, status=status.HTTP_201_CREATED)


_payroll_allowed = schedules.payroll_allowed


def _report_user(request):
    user = _staff(request)
    if not has_perm(user, "reports.view"):
        raise PermissionDenied("You do not have access to reports.")
    return user


class ReportCatalogueView(APIView):
    permission_classes = BASE

    def get(self, request):
        user = _report_user(request)
        return Response([{"key": key, "title": title, "section": section, "grouped": grouped}
                         for key, (title, section, _fn, grouped) in library.REPORTS.items()
                         if key != "payroll" or _payroll_allowed(user)])


class ReportView(APIView):
    """One report as JSON, CSV or PDF (`?export=csv|pdf`). Branch staff are always limited to their branch."""

    permission_classes = BASE

    def get(self, request, key):
        user = _report_user(request)
        spec = library.REPORTS.get(key)
        if spec is None or (key == "payroll" and not _payroll_allowed(user)):
            return Response({"error": {"code": "not_found", "message": "Unknown report.", "details": None}}, status=404)
        title, _section, build, _grouped = spec
        start, end = _period(request, user, REPORT_MAX_DAYS)
        group = request.query_params.get("group") or "month"
        if group not in library.GROUPS:
            raise ValidationError({"group": f"Allowed values: {list(library.GROUPS)}"})
        allocate = request.query_params.get("allocate") or "days"
        if allocate not in library.ALLOCATIONS:
            raise ValidationError({"allocate": f"Allowed values: {list(library.ALLOCATIONS)}"})
        if user.is_branch_restricted:
            branch_id = str(user.branch_id) if user.branch_id else "00000000-0000-0000-0000-000000000000"
        else:
            branch_id = _uuid(request, "branch")
        scope = library.Scope(tenant=user.tenant, start=start, end=end, branch_id=branch_id, group=group,
                              include_payroll=_payroll_allowed(user), allocate=allocate)
        report = build(scope)
        fmt = request.query_params.get("export")
        if not fmt:
            return Response({"key": key, "title": title, "from": start, "to": end, **report})
        if fmt not in ("csv", "pdf"):
            raise ValidationError({"export": "Use csv or pdf."})
        audit.record("report.exported", request=request, tenant=user.tenant, resource_type="Report", resource_id=key,
                     metadata={"format": fmt, "from": str(start), "to": str(end), "branch": branch_id})
        if fmt == "csv":
            response = HttpResponse(export.to_csv(report), content_type="text/csv; charset=utf-8")
        else:
            branch = Branch.objects.for_tenant(user.tenant).filter(pk=branch_id).first() if branch_id else None
            data = export.to_pdf(report, title=title, company=user.tenant.name,
                                 subtitle=f"{start} to {end} · {branch.name if branch else 'All branches'}")
            response = HttpResponse(data, content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="{key}-{start}-{end}.{fmt}"'
        response["Cache-Control"] = "private, no-store"
        return response


class ReportScheduleSerializer(serializers.ModelSerializer):
    title = serializers.SerializerMethodField()
    branch_name = serializers.CharField(source="branch.name", read_only=True, default=None)

    class Meta:
        model = ReportSchedule
        fields = ["id", "report", "title", "frequency", "format", "branch", "branch_name", "last_sent_at", "last_error"]
        read_only_fields = ["id", "branch", "last_sent_at", "last_error"]

    def get_title(self, obj):
        spec = library.REPORTS.get(obj.report)
        return spec[0] if spec else obj.report


class ReportScheduleListView(APIView):
    """Each person manages only the emails sent to their own address."""

    permission_classes = BASE

    def get(self, request):
        user = _report_user(request)
        qs = ReportSchedule.objects.for_tenant(user.tenant).filter(owner=user).select_related("branch")
        return Response(ReportScheduleSerializer(qs, many=True).data)

    def post(self, request):
        user = _report_user(request)
        serializer = ReportScheduleSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        key = data["report"]
        if key not in library.REPORTS or (key == "payroll" and not _payroll_allowed(user)):
            raise ValidationError({"report": "Unknown report."})
        branch = None
        if user.is_branch_restricted:
            if not user.branch_id:
                raise PermissionDenied("You are not assigned to a branch.")
            branch = user.branch
        elif request.data.get("branch"):
            try:
                branch_id = UUID(str(request.data["branch"]))
            except ValueError:
                raise ValidationError({"branch": "Invalid id."})
            branch = get_object_or_404(Branch.objects.for_tenant(user.tenant), pk=branch_id)
        try:
            schedule = schedules.create(request=request, user=user, report=key, frequency=data["frequency"],
                                        fmt=data.get("format", "pdf"), branch=branch)
        except schedules.ScheduleError as exc:
            raise ValidationError({"detail": str(exc)})
        return Response(ReportScheduleSerializer(schedule).data, status=status.HTTP_201_CREATED)


class ReportScheduleDetailView(APIView):
    permission_classes = BASE

    def delete(self, request, schedule_id):
        user = _staff(request)  # someone who lost report access can still switch their emails off
        schedule = get_object_or_404(ReportSchedule.objects.for_tenant(user.tenant).filter(owner=user), pk=schedule_id)
        audit.record("report.schedule_removed", request=request, tenant=user.tenant, resource=schedule)
        schedule.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
