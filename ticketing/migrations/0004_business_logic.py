from pathlib import Path

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("ticketing", "0003_audit")]
    operations = [
        migrations.RunSQL(
            (Path(__file__).resolve().parents[1] / "sql" / "business.sql").read_text(
                encoding="utf-8"
            )
        )
    ]
