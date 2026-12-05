"""Create 'collected' ledger lines for deposits taken before the ledger existed."""
from django.db import migrations


def forwards(apps, schema_editor):
    Payment = apps.get_model("payments", "Payment")
    DepositEntry = apps.get_model("rentals", "DepositEntry")
    for p in Payment.objects.filter(status="succeeded", deposit_part__gt=0):
        if not DepositEntry.objects.filter(payment=p, entry_type="collected").exists():
            DepositEntry.objects.create(tenant_id=p.tenant_id, reservation_id=p.reservation_id, entry_type="collected",
                                        amount=p.deposit_part, payment=p, recorded_by_id=p.recorded_by_id,
                                        reason=f"Collected with payment {p.reference}")


class Migration(migrations.Migration):
    dependencies = [("rentals", "0002_damagerecord_depositentry_depositdispute_and_more"), ("payments", "0001_initial")]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
