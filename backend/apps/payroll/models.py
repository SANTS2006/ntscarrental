from django.db import models

from apps.core.models import TenantScopedModel


class SalaryStructure(TenantScopedModel):
    """What an employee is paid from a given date. A change is a NEW structure, so history is preserved."""

    class Basis(models.TextChoices):
        MONTHLY = "monthly", "Monthly salary"
        WEEKLY = "weekly", "Weekly salary"
        DAILY = "daily", "Daily wage"
        COMMISSION = "commission", "Commission based"

    employee = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="salary_structures")
    basis = models.CharField(max_length=10, choices=Basis.choices)
    base_amount = models.DecimalField(max_digits=12, decimal_places=2)  # per month/week/day; retainer if commission
    commission_percent = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    effective_from = models.DateField()
    note = models.CharField(max_length=300, blank=True)
    created_by = models.ForeignKey("accounts.User", null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-effective_from", "-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["employee", "effective_from"], name="salary_one_per_employee_per_date"),
            models.CheckConstraint(condition=models.Q(base_amount__gte=0, commission_percent__gte=0,
                                                      commission_percent__lte=100), name="salary_values_valid"),
        ]


class SalaryComponent(TenantScopedModel):
    class Kind(models.TextChoices):
        ALLOWANCE = "allowance", "Allowance"
        BONUS = "bonus", "Bonus"
        OVERTIME = "overtime", "Overtime"
        DEDUCTION = "deduction", "Deduction"
        TAX = "tax", "Tax / statutory deduction"

    class Calculation(models.TextChoices):
        FIXED = "fixed", "Fixed amount"
        PERCENT = "percent_of_basic", "Percent of basic"

    EARNINGS = (Kind.ALLOWANCE, Kind.BONUS, Kind.OVERTIME)

    structure = models.ForeignKey(SalaryStructure, on_delete=models.CASCADE, related_name="components")
    name = models.CharField(max_length=60)  # e.g. Transport, Housing, Meal, NASSIT
    kind = models.CharField(max_length=10, choices=Kind.choices)
    calculation = models.CharField(max_length=18, choices=Calculation.choices, default=Calculation.FIXED)
    value = models.DecimalField(max_digits=12, decimal_places=2)

    class Meta:
        ordering = ["kind", "name"]
        constraints = [models.CheckConstraint(condition=models.Q(value__gte=0), name="salary_component_non_negative")]


class PayrollRun(TenantScopedModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        APPROVED = "approved", "Approved"
        PAID = "paid", "Paid"
        CANCELLED = "cancelled", "Cancelled"

    frequency = models.CharField(max_length=10, choices=SalaryStructure.Basis.choices)
    period_start = models.DateField()
    period_end = models.DateField()
    branch = models.ForeignKey("branches.Branch", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT, db_index=True)
    created_by = models.ForeignKey("accounts.User", null=True, on_delete=models.SET_NULL, related_name="+")
    approved_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-period_start", "-created_at"]
        constraints = [models.CheckConstraint(condition=models.Q(period_end__gte=models.F("period_start")),
                                              name="payroll_period_valid")]


class PayrollItem(TenantScopedModel):
    """One employee's pay in one run. Once paid it is the payslip and never changes."""

    run = models.ForeignKey(PayrollRun, on_delete=models.CASCADE, related_name="items")
    employee = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="payroll_items")
    basic = models.DecimalField(max_digits=12, decimal_places=2)
    earnings = models.DecimalField(max_digits=12, decimal_places=2)  # allowances, bonuses, overtime, commission
    deductions = models.DecimalField(max_digits=12, decimal_places=2)
    taxes = models.DecimalField(max_digits=12, decimal_places=2)
    gross = models.DecimalField(max_digits=12, decimal_places=2)
    net = models.DecimalField(max_digits=12, decimal_places=2)
    currency = models.CharField(max_length=3)
    lines = models.JSONField(default=list)  # [{"kind","name","amount","adjustment"}]
    days_worked = models.PositiveSmallIntegerField(null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    paid_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    payment_method = models.CharField(max_length=30, blank=True)
    payment_reference = models.CharField(max_length=80, blank=True)
    payslip_number = models.CharField(max_length=30, blank=True)

    class Meta:
        ordering = ["employee__full_name"]
        constraints = [models.UniqueConstraint(fields=["run", "employee"], name="payroll_item_once_per_run")]

    def save(self, *args, **kwargs):
        if not self._state.adding and PayrollItem.objects.filter(pk=self.pk, paid_at__isnull=False).exists():
            raise ValueError("A paid payslip cannot be changed.")
        super().save(*args, **kwargs)
