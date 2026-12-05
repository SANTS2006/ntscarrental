"""PostgreSQL-only: make double booking impossible at the database level.

Two ACTIVE blocks (released_at IS NULL) of the same vehicle may never overlap (half-open ranges, so
back-to-back bookings are fine). Skipped on other databases, where the service-layer row lock + overlap
check still applies. Requires the btree_gist extension (available on Neon).
"""
from django.db import migrations

ADD = """
CREATE EXTENSION IF NOT EXISTS btree_gist;
ALTER TABLE fleet_vehicleblock ADD CONSTRAINT vehicleblock_no_overlap
    EXCLUDE USING gist (vehicle_id WITH =, tstzrange(start_at, end_at, '[)') WITH &&)
    WHERE (released_at IS NULL);
"""
DROP = "ALTER TABLE fleet_vehicleblock DROP CONSTRAINT IF EXISTS vehicleblock_no_overlap;"


def forwards(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(ADD)


def backwards(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(DROP)


class Migration(migrations.Migration):
    dependencies = [("fleet", "0001_initial")]
    operations = [migrations.RunPython(forwards, backwards)]
