"""Pricing engine. Pure calculation: no request data is trusted, all money is Decimal.

How a quote is built:
  1. Billable days = ceil(duration / 24h), minimum 1.
  2. Base price = cheapest of daily / weekly+daily / monthly+weekly+daily packages from the VEHICLE's own rates.
  3. Day-based rules (seasonal, holiday, promotion, weekend) add or remove a percentage of the average base
     price for each rental day they cover (dates are company-local).
  4. The best matching long-term discount (min days) is applied to base + day adjustments.
  5. Extras are added (per day x days, or per rental) with quantity limits.
  6. Tax = company tax rate x subtotal. The security deposit is reported separately and is NOT revenue.
"""
import math
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from apps.fleet.services import tenant_zone

CENT = Decimal("0.01")


def q(value) -> Decimal:
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


class QuoteError(ValueError):
    pass


def billable_days(start, end) -> int:
    return max(1, math.ceil((end - start) / timedelta(hours=24)))


def _best_package(daily: Decimal, weekly, monthly, days: int) -> tuple[Decimal, str]:
    def with_weekly(n):
        if weekly and n >= 7:
            w, r = divmod(n, 7)
            return weekly * w + daily * r, f"{w} week(s) + {r} day(s)"
        return daily * n, f"{n} day(s)"

    options = [(daily * days, f"{days} day(s)"), with_weekly(days)]
    if monthly and days >= 30:
        m, r = divmod(days, 30)
        rest, label = with_weekly(r)
        options.append((monthly * m + rest, f"{m} month(s) + {label}"))
    return min(options, key=lambda o: o[0])


def compute_quote(*, vehicle, start, end, extras, rules, extra_requests, tax_percent, currency, tenant) -> dict:
    """`extras`: {id: RentalExtra} available; `extra_requests`: [{"extra": id, "quantity": n}]."""
    days = billable_days(start, end)
    daily, weekly, monthly = vehicle.daily_rate, vehicle.weekly_rate, vehicle.monthly_rate
    base, package = _best_package(daily, weekly, monthly, days)
    lines = [{"type": "base", "label": f"{vehicle.name}: {package}", "amount": str(q(base))}]

    zone = tenant_zone(tenant)
    first_day = start.astimezone(zone).date()
    avg_day = base / days
    applicable = [r for r in rules if r.category_id in (None, vehicle.category_id)]
    adjustments = Decimal("0")
    applied = []
    for r in (x for x in applicable if x.kind != "long_term"):
        covered = 0
        for i in range(days):
            d = first_day + timedelta(days=i)
            if r.kind == "weekend":
                hit = d.weekday() >= 5 and (not r.start_date or r.start_date <= d) and (not r.end_date or d <= r.end_date)
            else:
                hit = bool(r.start_date and r.end_date and r.start_date <= d <= r.end_date)
            covered += 1 if hit else 0
        if covered:
            amount = avg_day * covered * r.adjustment_percent / 100
            adjustments += amount
            applied.append({"rule": str(r.pk), "name": r.name, "kind": r.kind, "percent": str(r.adjustment_percent),
                            "days": covered})
            lines.append({"type": "rule", "label": f"{r.name} ({r.adjustment_percent:+}% on {covered} day(s))",
                          "amount": str(q(amount))})
    adjustments = max(adjustments, -base * Decimal("0.9"))  # rules can never remove more than 90% of the base

    long_term = [r for r in applicable if r.kind == "long_term" and r.min_days and days >= r.min_days]
    if long_term:
        best = min(long_term, key=lambda r: r.adjustment_percent)
        amount = (base + adjustments) * best.adjustment_percent / 100
        adjustments += amount
        applied.append({"rule": str(best.pk), "name": best.name, "kind": "long_term",
                        "percent": str(best.adjustment_percent), "days": days})
        lines.append({"type": "rule", "label": f"{best.name} ({best.adjustment_percent:+}%)", "amount": str(q(amount))})

    extras_total = Decimal("0")
    chosen = []
    seen = set()
    for req in extra_requests:
        eid, qty = str(req.get("extra")), req.get("quantity", 1)
        if eid in seen:
            raise QuoteError("Each extra can only be listed once.")
        seen.add(eid)
        extra = extras.get(eid)
        if extra is None:
            raise QuoteError("One of the selected extras is not available.")
        if not isinstance(qty, int) or isinstance(qty, bool) or not 1 <= qty <= extra.max_quantity:
            raise QuoteError(f"Quantity for '{extra.name}' must be between 1 and {extra.max_quantity}.")
        amount = extra.price * qty * (days if extra.charged == "per_day" else 1)
        extras_total += amount
        chosen.append({"extra": str(extra.pk), "name": extra.name, "kind": extra.kind, "unit_price": str(q(extra.price)),
                       "charged": extra.charged, "quantity": qty, "amount": str(q(amount))})
        lines.append({"type": "extra", "label": f"{extra.name} x{qty}", "amount": str(q(amount))})

    subtotal = q(base) + q(adjustments) + q(extras_total)
    tax = q(subtotal * tax_percent / 100)
    total = subtotal + tax
    return {
        "currency": currency, "days": days, "start_at": start.isoformat(), "end_at": end.isoformat(),
        "vehicle": {"id": str(vehicle.pk), "name": vehicle.name, "daily_rate": str(daily),
                    "weekly_rate": str(weekly) if weekly else None, "monthly_rate": str(monthly) if monthly else None},
        "base_amount": str(q(base)), "adjustments_amount": str(q(adjustments)), "extras_amount": str(q(extras_total)),
        "subtotal": str(subtotal), "tax_percent": str(tax_percent), "tax_amount": str(tax), "total": str(total),
        "security_deposit": str(q(vehicle.security_deposit)), "due_now": str(total + q(vehicle.security_deposit)),
        "rules_applied": applied, "extras": chosen, "lines": lines,
        "mileage_charge_per_km": str(q(vehicle.extra_mileage_charge)),
        "included_km_per_day": vehicle.included_km_per_day,  # frozen with the booking
        "late_return_charge": str(q(vehicle.late_return_charge)),
    }
