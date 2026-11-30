"""Business logic of the dashboard (owner: Ilyes): assembles lake, stock API and Prometheus data."""

from app.exceptions import NotImplementedYet
from app.repositories.lake_repository import LakeRepository


class DashboardService:
    def __init__(self, lake: LakeRepository):
        self.lake = lake

    def summary(self):
        return self.lake.kpis_today()

    def hourly_orders(self):
        return self.lake.orders_hourly()

    def low_stock(self, threshold: int):
        raise NotImplementedYet("stock API /v1/inventory/stock?below= + product names from the catalog")

    def alerts(self, limit: int):
        return self.lake.latest_alerts(limit)

    def alerts_stream(self):
        raise NotImplementedYet("Server-Sent Events fed by a Kafka consumer on topic alerts")

    def services_health(self):
        raise NotImplementedYet("Prometheus: up, p95 latency, error rate per service")
