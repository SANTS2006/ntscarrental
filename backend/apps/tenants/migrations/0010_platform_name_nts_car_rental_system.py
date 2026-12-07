from django.db import migrations, models


def rename(apps, schema_editor):
    # Only the old built-in names are replaced; a name the administrator chose is left alone.
    apps.get_model("tenants", "PlatformSettings").objects.filter(
        platform_name__in=["NTSCARRENTAL", "NTS CAR RENTAL SYSTEM"]).update(platform_name="NTS Car Rental System")


class Migration(migrations.Migration):
    dependencies = [("tenants", "0009_alter_tenant_logo")]

    operations = [
        migrations.AlterField(model_name="platformsettings", name="platform_name",
                              field=models.CharField(default="NTS Car Rental System", max_length=80)),
        migrations.RunPython(rename, migrations.RunPython.noop),
    ]
