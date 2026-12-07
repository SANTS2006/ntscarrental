from django.db import migrations, models


def to_sle(apps, schema_editor):
    # Platform default and plan prices move to SLE. A company's own currency is not touched: it may already
    # hold bookings, expenses or salaries in that currency, and it is set by the company under Settings.
    apps.get_model("tenants", "PlatformSettings").objects.exclude(default_currency="SLE").update(default_currency="SLE")
    apps.get_model("tenants", "SubscriptionPlan").objects.exclude(currency="SLE").update(currency="SLE")


class Migration(migrations.Migration):
    dependencies = [("tenants", "0010_platform_name_nts_car_rental_system")]

    operations = [
        migrations.AlterField(model_name="platformsettings", name="default_currency",
                              field=models.CharField(default="SLE", max_length=3)),
        migrations.AlterField(model_name="subscriptionplan", name="currency",
                              field=models.CharField(default="SLE", max_length=3)),
        migrations.RunPython(to_sle, migrations.RunPython.noop),
    ]
