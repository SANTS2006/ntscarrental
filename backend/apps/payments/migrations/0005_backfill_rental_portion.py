"""Estimate the rental part of refunds processed before it was recorded: whatever did not come out of the
deposit ledger for that payment, never more than the payment's rental part."""
from decimal import Decimal

from django.db import migrations
from django.db.models import Sum


def forwards(apps, schema_editor):
    Refund = apps.get_model("payments", "Refund")
    DepositEntry = apps.get_model("rentals", "DepositEntry")
    for payment_id in Refund.objects.filter(status="processed").values_list("payment_id", flat=True).distinct():
        from_deposit = DepositEntry.objects.filter(payment_id=payment_id, entry_type="refund").aggregate(
            s=Sum("amount"))["s"] or Decimal("0")
        rows = Refund.objects.filter(payment_id=payment_id, status="processed").select_related("payment").order_by("updated_at")
        rental_left = rows[0].payment.rental_part
        for refund in rows:
            used = min(from_deposit, refund.amount)
            from_deposit -= used
            portion = max(min(refund.amount - used, rental_left), Decimal("0"))
            rental_left -= portion
            Refund.objects.filter(pk=refund.pk).update(rental_portion=portion)


class Migration(migrations.Migration):
    dependencies = [("payments", "0004_refund_rental_portion"), ("rentals", "0003_backfill_deposit_ledger")]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
