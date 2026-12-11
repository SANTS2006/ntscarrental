"""Platform analytics: every number is counted or summed from the database, in the period asked for.

Subscription money (what companies pay the platform) is kept apart from the companies' own business data.
"""
from datetime import date, datetime, timedelta
from decimal import Decimal

from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncDay
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import Role, User
from apps.core.permissions import platform_perm
from apps.billing import limits, services as billing
from apps.billing.models import PlatformWithdrawal, SubscriptionInvoice as Invoice

from .models import SubscriptionPlan, Tenant
from .views import PLATFORM_ONLY, _fleet_and_booking_totals

RANGES = {"today": 0, "7d": 7, "30d": 30, "90d": 90}


def period(params) -> tuple[datetime, datetime]:
    now = timezone.now()
    key = params.get("range", "30d")
    if key == "year":
        start = now.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
    elif key == "custom":
        try:
            a, b = date.fromisoformat(params["from"]), date.fromisoformat(params["to"])
        except (KeyError, ValueError):
            raise ValidationError({"detail": "Give a from and to date for a custom range."})
        if a > b:
            raise ValidationError({"detail": "The start date is after the end date."})
        tz = timezone.get_current_timezone()
        return (timezone.make_aware(datetime.combine(a, datetime.min.time()), tz),
                timezone.make_aware(datetime.combine(b, datetime.max.time()), tz))
    elif key in RANGES:
        start = (now - timedelta(days=RANGES[key])).replace(hour=0, minute=0, second=0, microsecond=0)
    else:
        raise ValidationError({"detail": "Unknown range."})
    return start, now


def monthly_value(plan) -> Decimal:
    return plan.price / (12 if plan.billing_period == "annual" else 1)


class PlatformAnalyticsView(APIView):
    permission_classes = [*PLATFORM_ONLY, platform_perm("finance.view")]

    def get(self, request):
        start, end = period(request.query_params)
        paid = Invoice.objects.filter(status=Invoice.Status.PAID)
        in_period = paid.filter(paid_at__gte=start, paid_at__lte=end)
        status_counts = dict(Tenant.objects.values_list("status").annotate(n=Count("id")))
        live = Tenant.objects.filter(status__in=Tenant.LIVE_STATUSES, plan__isnull=False).select_related("plan")

        mrr: dict[str, Decimal] = {}
        for t in live:
            if t.status == Tenant.Status.ACTIVE and billing.self_service(t.plan):
                mrr[t.plan.currency] = mrr.get(t.plan.currency, Decimal("0")) + monthly_value(t.plan)

        by_plan = []
        for p in SubscriptionPlan.objects.all():
            revenue = in_period.filter(plan=p).aggregate(t=Sum("amount"))["t"] or Decimal("0")
            by_plan.append({"plan": p.name, "code": p.code, "currency": p.currency,
                            "subscribers": Tenant.objects.filter(plan=p).exclude(status=Tenant.Status.DELETED).count(),
                            "trial": Tenant.objects.filter(plan=p, status=Tenant.Status.TRIAL).count(),
                            "revenue": f"{revenue:.2f}"})

        daily = (in_period.annotate(day=TruncDay("paid_at")).values("day", "currency")
                 .annotate(total=Sum("amount")).order_by("day"))
        ever_paid = Tenant.objects.filter(pk__in=Invoice.objects.filter(status="paid").values("tenant_id")).count()
        left_trial = Tenant.objects.exclude(status=Tenant.Status.TRIAL).exclude(status=Tenant.Status.DELETED).count()

        near, renewals, overdue = [], [], []
        today = timezone.localdate()
        for t in live:
            use, allowed = limits.usage(t), limits.of_plan(t.plan)
            for key in ("branches", "staff", "vehicles"):
                if allowed[key] and use[key] / allowed[key] >= 0.8:
                    near.append({"company": t.name, "limit": key, "used": use[key], "allowed": allowed[key]})
            until = billing.paid_through(t)
            if until and today <= until <= today + timedelta(days=14):
                renewals.append({"company": t.name, "plan": t.plan.name, "ends": until})
        for t in Tenant.objects.filter(status=Tenant.Status.SUSPENDED, suspension_kind="subscription"):
            overdue.append({"company": t.name, "since": t.status_changed_at})

        counts = {s: Invoice.objects.filter(status=s, created_at__gte=start, created_at__lte=end).count()
                  for s in ("paid", "open", "void")}
        done = counts["paid"] + counts["void"]
        wd = PlatformWithdrawal.objects.filter(status="completed", created_at__gte=start, created_at__lte=end)
        return Response({
            "range": {"from": start, "to": end},
            "companies": {"total": sum(v for k, v in status_counts.items() if k != "deleted"),
                          "active": status_counts.get("active", 0), "trial": status_counts.get("trial", 0),
                          "suspended": status_counts.get("suspended", 0), "deleted": status_counts.get("deleted", 0),
                          "new_in_period": Tenant.objects.filter(created_at__gte=start, created_at__lte=end).count()},
            "users": User.objects.exclude(role=Role.PLATFORM_ADMIN).count(),
            "subscriptions": {
                "mrr": [{"currency": c, "value": f"{v:.2f}"} for c, v in sorted(mrr.items())],
                "arr": [{"currency": c, "value": f"{v * 12:.2f}"} for c, v in sorted(mrr.items())],
                "trial_conversion_percent": round(100 * ever_paid / (ever_paid + max(left_trial - ever_paid, 0) + status_counts.get("trial", 0)), 1)
                if (ever_paid + status_counts.get("trial", 0) + left_trial) else 0,
                "by_plan": by_plan},
            "payments": {**counts, "success_rate_percent": round(100 * counts["paid"] / done, 1) if done else None,
                         "revenue": [{"currency": r["currency"], "total": f"{r['total']:.2f}"} for r in
                                     in_period.values("currency").annotate(total=Sum("amount")).order_by("currency")],
                         "daily": [{"day": r["day"].date().isoformat(), "currency": r["currency"], "total": f"{r['total']:.2f}"}
                                   for r in daily]},
            "withdrawals": {"count": wd.count(), "total": f"{(wd.aggregate(t=Sum('amount'))['t'] or Decimal('0')):.2f}"},
            "attention": {"near_limits": near[:20], "upcoming_renewals": renewals[:20], "overdue": overdue[:20]},
            "operations": _fleet_and_booking_totals(),
        })
