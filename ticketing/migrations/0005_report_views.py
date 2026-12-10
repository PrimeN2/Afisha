from pathlib import Path

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("ticketing", "0004_business_logic")]
    operations = [
        migrations.RunSQL(
            (Path(__file__).resolve().parents[1] / "sql" / "report_views.sql").read_text(
                encoding="utf-8"
            ),
            "DROP MATERIALIZED VIEW mv_monthly_sales; DROP VIEW v_event_availability, v_order_details",
        )
    ]
