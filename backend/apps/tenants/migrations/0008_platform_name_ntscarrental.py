from django.db import migrations, models


def rename(apps, schema_editor):
    # Only the old built-in name is replaced; a name the administrator chose is left alone.
    apps.get_model("tenants", "PlatformSettings").objects.filter(platform_name="Rental Platform").update(
        platform_name="NTSCARRENTAL")


class Migration(migrations.Migration):
    dependencies = [("tenants", "0007_contactmessage")]

    operations = [
        migrations.AlterField(model_name="platformsettings", name="platform_name",
                              field=models.CharField(default="NTSCARRENTAL", max_length=80)),
        migrations.RunPython(rename, migrations.RunPython.noop),
    ]
