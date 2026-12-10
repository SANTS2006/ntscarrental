from datetime import date
from decimal import Decimal
from uuid import UUID

from django.db import IntegrityError, transaction
from django.http import HttpResponse
from rest_framework.throttling import UserRateThrottle
from rest_framework import serializers, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.generics import get_object_or_404
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.throttling import SensitiveWriteThrottle
from apps.accounts.models import Role, User
from apps.accounts.rbac import has_perm
from apps.audit import services as audit
from apps.branches.models import Branch
from apps.core.permissions import CustomerEmailVerified, PasswordChangeNotRequired, plan_feature
from apps.rentals import pdf

from . import services
from .models import PayrollItem, PayrollRun, SalaryComponent, SalaryStructure

BASE = [IsAuthenticated, PasswordChangeNotRequired, CustomerEmailVerified, plan_feature("payroll")]


def _employee_user(request):
    user = request.user
    if user.role == Role.CUSTOMER or user.tenant is None:
        raise PermissionDenied("Payroll is for company staff.")
    return user


def _manager(request):
    """Company admin, or someone individually granted payroll.manage."""
    user = _employee_user(request)
    if not has_perm(user, "payroll.manage"):
        raise PermissionDenied("You do not have access to payroll.")
    return user


def _employees(user):
    qs = services.eligible_employees(user.tenant)
    if user.is_branch_restricted:
        qs = qs.filter(branch_id=user.branch_id) if user.branch_id else qs.none()
    return qs


def _runs(user):
    qs = PayrollRun.objects.for_tenant(user.tenant)
    if user.is_branch_restricted:
        qs = qs.filter(branch_id=user.branch_id) if user.branch_id else qs.none()
    return qs


def _bad(exc):
    raise ValidationError({"detail": str(exc)})


class ComponentSerializer(serializers.ModelSerializer):
    class Meta:
        model = SalaryComponent
        fields = ["name", "kind", "calculation", "value"]
        extra_kwargs = {"value": {"min_value": Decimal("0")}}

    def validate(self, attrs):
        if attrs.get("calculation") == SalaryComponent.Calculation.PERCENT and attrs["value"] > 100:
            raise serializers.ValidationError({"value": "A percentage cannot exceed 100."})
        return attrs


class StructureSerializer(serializers.ModelSerializer):
    components = ComponentSerializer(many=True, required=False)
    employee_name = serializers.CharField(source="employee.full_name", read_only=True)

    class Meta:
        model = SalaryStructure
        fields = ["id", "employee", "employee_name", "basis", "base_amount", "commission_percent", "effective_from",
                  "note", "components", "created_at"]
        read_only_fields = ["id", "created_at"]
        extra_kwargs = {"base_amount": {"min_value": Decimal("0")},
                        "commission_percent": {"min_value": Decimal("0"), "max_value": Decimal("100")}}
        validators: list = []  # uniqueness is reported in `create` with a clearer message

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        request = self.context.get("request")
        if request is not None:
            self.fields["employee"].queryset = _employees(request.user)


class StructureView(APIView):
    throttle_classes = [UserRateThrottle, SensitiveWriteThrottle]
    permission_classes = BASE

    def get(self, request):
        user = _manager(request)
        qs = (SalaryStructure.objects.for_tenant(user.tenant).filter(employee__in=_employees(user))
              .select_related("employee").prefetch_related("components"))
        if request.query_params.get("employee"):
            try:
                qs = qs.filter(employee_id=UUID(request.query_params["employee"]))
            except ValueError:
                raise ValidationError({"employee": "Invalid id."})
        return Response(StructureSerializer(qs[:300], many=True).data)

    def post(self, request):
        user = _manager(request)
        data = StructureSerializer(data=request.data, context={"request": request})
        data.is_valid(raise_exception=True)
        v = dict(data.validated_data)
        components = v.pop("components", [])
        if v["employee"].pk == user.pk and user.role != Role.COMPANY_ADMIN:
            _bad("You cannot set your own salary.")
        if len(components) > 20:
            _bad("At most 20 components.")
        previous = services.structure_for(v["employee"], v["effective_from"])
        try:
            with transaction.atomic():
                structure = SalaryStructure.objects.create(tenant=user.tenant, created_by=user, **v)
                SalaryComponent.objects.bulk_create(
                    [SalaryComponent(tenant=user.tenant, structure=structure, **c) for c in components])
        except IntegrityError:
            _bad("This employee already has a structure starting on that date.")
        audit.record("salary.changed", request=request, tenant=user.tenant, resource=structure,
                     before={"base_amount": str(previous.base_amount)} if previous else None,
                     after={"base_amount": str(structure.base_amount), "employee": str(structure.employee_id)})
        return Response(StructureSerializer(structure).data, status=status.HTTP_201_CREATED)


class PayrollEmployeesView(APIView):
    permission_classes = BASE

    def get(self, request):
        user = _manager(request)
        return Response([{"id": str(u.pk), "name": u.full_name, "role": u.role} for u in
                         _employees(user).order_by("full_name")])


class ItemSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source="employee.full_name", read_only=True)
    period_start = serializers.DateField(source="run.period_start", read_only=True)
    period_end = serializers.DateField(source="run.period_end", read_only=True)
    run_status = serializers.CharField(source="run.status", read_only=True)

    class Meta:
        model = PayrollItem
        fields = ["id", "employee", "employee_name", "period_start", "period_end", "run_status", "basic", "earnings",
                  "deductions", "taxes", "gross", "net", "currency", "lines", "days_worked", "paid_at",
                  "payment_method", "payment_reference", "payslip_number"]


class RunSerializer(serializers.ModelSerializer):
    branch_name = serializers.CharField(source="branch.name", read_only=True, default=None)
    total_net = serializers.SerializerMethodField()
    employees = serializers.SerializerMethodField()

    class Meta:
        model = PayrollRun
        fields = ["id", "frequency", "period_start", "period_end", "branch", "branch_name", "status", "total_net",
                  "employees", "created_at", "approved_at"]

    def get_total_net(self, obj):
        return str(sum((i.net for i in obj.items.all()), Decimal("0.00")))

    def get_employees(self, obj):
        return len(obj.items.all())


class RunInput(serializers.Serializer):
    frequency = serializers.ChoiceField(choices=SalaryStructure.Basis.choices)
    period_start = serializers.DateField()
    period_end = serializers.DateField()
    branch = serializers.UUIDField(required=False, allow_null=True, default=None)
    employees = serializers.ListField(child=serializers.UUIDField(), required=False, default=list, max_length=500)
    days_worked = serializers.DictField(child=serializers.IntegerField(min_value=0, max_value=31), required=False,
                                        default=dict)


class RunListView(APIView):
    throttle_classes = [UserRateThrottle, SensitiveWriteThrottle]
    permission_classes = BASE

    def get(self, request):
        user = _manager(request)
        return Response(RunSerializer(_runs(user).select_related("branch").prefetch_related("items")[:100], many=True).data)

    def post(self, request):
        user = _manager(request)
        data = RunInput(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        if user.is_branch_restricted:
            branch = user.branch
        else:
            branch = get_object_or_404(Branch.objects.for_tenant(user.tenant), pk=v["branch"]) if v["branch"] else None
        try:
            run, skipped = services.create_run(
                request=request, actor=user, frequency=v["frequency"], start=v["period_start"], end=v["period_end"],
                branch=branch, employee_ids=v["employees"] or None, days_worked=v["days_worked"])
        except services.PayrollError as exc:
            _bad(exc)
        return Response({**RunSerializer(run).data, "skipped": skipped}, status=status.HTTP_201_CREATED)


class RunDetailView(APIView):
    permission_classes = BASE

    def get(self, request, run_id):
        user = _manager(request)
        run = get_object_or_404(_runs(user), pk=run_id)
        return Response({**RunSerializer(run).data,
                         "items": ItemSerializer(run.items.select_related("employee", "run"), many=True).data})


class RunActionView(APIView):
    throttle_classes = [UserRateThrottle, SensitiveWriteThrottle]
    permission_classes = BASE
    action = None  # "approve" | "cancel"

    def post(self, request, run_id):
        user = _manager(request)
        run = get_object_or_404(_runs(user), pk=run_id)
        try:
            run = getattr(services, self.action)(request=request, actor=user, run=run)
        except services.PayrollError as exc:
            _bad(exc)
        return Response(RunSerializer(run).data)


class AdjustView(APIView):
    throttle_classes = [UserRateThrottle, SensitiveWriteThrottle]
    permission_classes = BASE

    def post(self, request, item_id):
        user = _manager(request)
        item = get_object_or_404(PayrollItem.objects.filter(run__in=_runs(user)).select_related("run"), pk=item_id)
        field = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("0.01"))
        try:
            amount = field.run_validation(request.data.get("amount"))
        except serializers.ValidationError as exc:
            raise ValidationError({"amount": exc.detail})
        try:
            item = services.adjust_item(request=request, actor=user, item=item, kind=str(request.data.get("kind", "")),
                                        name=str(request.data.get("name", "")), amount=amount)
        except services.PayrollError as exc:
            _bad(exc)
        return Response(ItemSerializer(item).data)


class PayView(APIView):
    throttle_classes = [UserRateThrottle, SensitiveWriteThrottle]
    permission_classes = BASE

    def post(self, request, item_id):
        user = _manager(request)
        item = get_object_or_404(PayrollItem.objects.filter(run__in=_runs(user)).select_related("run"), pk=item_id)
        try:
            item, created = services.pay_item(request=request, actor=user, item=item,
                                              method=str(request.data.get("method", "")),
                                              reference=str(request.data.get("reference", "")))
        except services.PayrollError as exc:
            _bad(exc)
        return Response(ItemSerializer(item).data, status=201 if created else 200)


def _my_items(user):
    """An employee sees their own pay only once it has been approved."""
    return (PayrollItem.objects.filter(employee=user, tenant=user.tenant, run__status__in=["approved", "paid"])
            .select_related("run", "employee").order_by("-run__period_start"))


class MySalaryView(APIView):
    permission_classes = BASE

    def get(self, request):
        user = _employee_user(request)
        current = services.structure_for(user, date.today())
        return Response({"structure": StructureSerializer(current).data if current else None,
                         "history": ItemSerializer(_my_items(user)[:60], many=True).data})


class PayslipView(APIView):
    permission_classes = BASE

    def get(self, request, item_id):
        user = _employee_user(request)
        mine = _my_items(user).filter(pk=item_id).first()
        item = mine
        if item is None:
            user = _manager(request) if has_perm(user, "payroll.manage") else None
            if user is None:
                return Response(status=status.HTTP_404_NOT_FOUND)
            item = get_object_or_404(PayrollItem.objects.filter(run__in=_runs(user))
                                     .select_related("run", "employee"), pk=item_id)
        if not item.paid_at:
            _bad("The payslip is available once the salary is paid.")
        rows = [("Basic salary", f"{item.currency} {item.basic}")] + [
            (x["name"], f"{'-' if x['kind'] in ('deduction', 'tax') else ''}{item.currency} {x['amount']}") for x in item.lines]
        data = pdf.render(f"Payslip {item.payslip_number}", [
            (item.tenant.name, [("Employee", item.employee.full_name), ("Role", item.employee.get_role_display()),
                                ("Period", f"{item.run.period_start} to {item.run.period_end}")]),
            ("Earnings and deductions", rows),
            ("Summary", [("Gross", f"{item.currency} {item.gross}"), ("Deductions", f"{item.currency} {item.deductions}"),
                         ("Taxes", f"{item.currency} {item.taxes}"), ("Net pay", f"{item.currency} {item.net}")]),
            ("Payment", [("Date", f"{item.paid_at:%Y-%m-%d}"), ("Method", item.payment_method.replace("_", " ")),
                         ("Reference", item.payment_reference or "-")]),
        ])
        response = HttpResponse(data, content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="{item.payslip_number}.pdf"'
        response["Cache-Control"] = "private, no-store"
        return response
