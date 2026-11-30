"""Reads the Delta tables of the lake consumption zone (owner: Ilyes).

TODO: read s3://consumption/kpis_daily, orders_hourly, alerts with the `deltalake` package (no Spark needed).
"""

from app.exceptions import NotImplementedYet


class LakeRepository:
    def kpis_today(self):
        raise NotImplementedYet("today's KPIs from consumption/kpis_daily")

    def orders_hourly(self):
        raise NotImplementedYet("orders per hour from consumption/orders_hourly")

    def latest_alerts(self, limit: int):
        raise NotImplementedYet("latest alerts, deduplicated on alert_id")
