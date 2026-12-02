"""Business logic of the dashboard (owner: Ilyes): assembles lake, Stock API, catalog and Prometheus data.

- KPIs, hours, top products: lake consumption zone (batch, `data_as_of` says how fresh)
- low stock, warehouse fill: Stock API, live (slide 6: never the stock tables), called with the caller's token
- product names: catalog; if it is down the figures are still shown, without names
- services health: Prometheus
"""

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx

from app.clients.catalog_client import CatalogClient
from app.clients.prometheus_client import PrometheusClient
from app.clients.resilience import CircuitOpen
from app.clients.stock_client import StockClient
from app.core.config import get_settings
from app.exceptions import DependencyUnavailable, NotImplementedYet
from app.repositories.lake_repository import LakeRepository
from app.schemas.dashboard import HourPoint, LowStockLine, ServiceHealth, Summary, TopProduct, WarehouseLine

DOWN_ERRORS = (CircuitOpen, httpx.HTTPError)
DEGRADED_ERROR_RATE = 0.05  # more than 5 % of answers in 5xx
DEGRADED_P95_MS = 1000.0


def wall_clock(ts: datetime) -> datetime:
    """The lake stores Paris wall-clock hours in a UTC-typed column: read back the wall clock as is."""
    return ts.replace(tzinfo=None)


class DashboardService:
    def __init__(
        self,
        lake: LakeRepository,
        stock: StockClient | None = None,
        catalog: CatalogClient | None = None,
        prometheus: PrometheusClient | None = None,
        now: datetime | None = None,
    ):
        self.lake, self.stock, self.catalog, self.prometheus = lake, stock, catalog, prometheus
        self.tz = ZoneInfo(get_settings().lake_tz)
        self._now = now

    def now(self) -> datetime:
        return self._now or datetime.now(timezone.utc)  # noqa: UP017

    def today(self) -> date:
        return self.now().astimezone(self.tz).date()

    # ------------------------------------------------------------ lake

    def _summary(self, day: date, row: dict | None) -> Summary:
        if row is None:  # no order that day, or the lake has not run yet
            return Summary(
                day=day, orders_today=0, revenue_today_cents=0, average_basket_cents=0, computed_at=self.now()
            )
        return Summary(
            day=day,
            orders_today=row["orders"],
            orders_placed=row["orders_placed"],
            revenue_today_cents=row["revenue_cents"],
            average_basket_cents=row["average_basket_cents"],
            failed_payments=row["failed_payments"],
            stockout_rate=row["stockout_rate"],
            sessions=row["sessions"],
            conversion_rate=row["conversion_rate"],
            abandoned_carts=row["abandoned_carts"],
            computed_at=self.now(),
            data_as_of=row["computed_at"],
        )

    def summary(self, day: date | None = None) -> Summary:
        day = day or self.today()
        return self._summary(day, self.lake.kpis(day))

    def daily(self, days: int) -> list[Summary]:
        return [self._summary(r["day"], r) for r in self.lake.kpis_history(self.today(), days)]

    def hourly_orders(self, day: date | None = None) -> list[HourPoint]:
        """Always 24 points (0 for hours without orders), so the chart has no holes."""
        day = day or self.today()
        found = {wall_clock(r["hour"]).hour: r for r in self.lake.orders_hourly(day)}
        start = datetime(day.year, day.month, day.day, tzinfo=self.tz)
        points = []
        for h in range(24):
            r = found.get(h)
            hour = (start + timedelta(hours=h)).replace(tzinfo=self.tz)
            points.append(
                HourPoint(hour=hour, orders=r["orders"] if r else 0, revenue_cents=r["revenue_cents"] if r else 0)
            )
        return points

    async def _names(self, token: str) -> dict[int, str]:
        if self.catalog is None:
            return {}
        try:
            return await self.catalog.names(token)
        except (*DOWN_ERRORS, KeyError, TypeError):
            return {}  # figures without names rather than no figures

    async def top_products(self, token: str, day: date | None = None, limit: int = 10) -> list[TopProduct]:
        rows = self.lake.top_products(day or self.today(), limit)
        names = await self._names(token) if rows else {}
        return [
            TopProduct(
                **{k: r[k] for k in ("rank", "product_id", "units", "revenue_cents")},
                product_name=names.get(r["product_id"]),
            )
            for r in rows
        ]

    # ------------------------------------------------------------ Stock API (live)

    async def _stock_call(self, call):
        try:
            return await call
        except DOWN_ERRORS as exc:
            raise DependencyUnavailable("stock service unavailable, retry later") from exc

    async def low_stock(self, token: str, threshold: int) -> list[LowStockLine]:
        lines = await self._stock_call(self.stock.low_stock(threshold, token))
        warehouses = {w["id"]: w["name"] for w in await self._stock_call(self.stock.warehouses(token))}
        names = await self._names(token)
        lines = sorted(lines, key=lambda line: (line["quantity"], line["product_id"], line["warehouse_id"]))
        return [
            LowStockLine(
                product_id=line["product_id"],
                product_name=names.get(line["product_id"]),
                warehouse_id=line["warehouse_id"],
                warehouse=warehouses.get(line["warehouse_id"]),
                quantity=line["quantity"],
            )
            for line in lines
        ]

    async def warehouses(self, token: str) -> list[WarehouseLine]:
        live = await self._stock_call(self.stock.warehouses(token))
        shipped = {r["warehouse_id"]: r["units_shipped"] for r in self.lake.warehouse_fill(self.today())}
        return [
            WarehouseLine(
                warehouse_id=w["id"],
                warehouse=w["name"],
                stored_units=w["stored_units"],
                capacity_units=w["capacity_units"],
                fill_rate=w["fill_rate"],
                near_saturation=w["status"] == "near_saturation",
                units_shipped_today=shipped.get(w["id"], 0),
            )
            for w in live
        ]

    # ------------------------------------------------------------ Prometheus

    async def services_health(self) -> list[ServiceHealth]:
        try:
            up, rps, errors, p95 = [await self.prometheus.instant(q) for q in ("up", "rps", "errors", "p95")]
        except DOWN_ERRORS as exc:
            raise DependencyUnavailable("prometheus unavailable, retry later") from exc
        out = []
        for instance in get_settings().services:
            rate = rps.get(instance)
            error_rate = (errors.get(instance, 0.0) / rate) if rate else None
            p95_ms = p95[instance] * 1000 if instance in p95 else None
            if up.get(instance, 0.0) < 1:
                status = "down"
            elif (error_rate or 0) > DEGRADED_ERROR_RATE or (p95_ms or 0) > DEGRADED_P95_MS:
                status = "degraded"
            else:
                status = "ok"
            out.append(
                ServiceHealth(
                    service=instance.split(":")[0],
                    status=status,
                    p95_latency_ms=round(p95_ms, 1) if p95_ms is not None else None,
                    error_rate=round(error_rate, 4) if error_rate is not None else None,
                    requests_per_s=round(rate, 3) if rate is not None else None,
                )
            )
        return out

    # ------------------------------------------------------------ alerts (streaming step)

    def alerts(self, limit: int):
        raise NotImplementedYet("alerts are written by the streaming job (next step)")

    def alerts_stream(self):
        raise NotImplementedYet("Server-Sent Events fed by a Kafka consumer on topic alerts")
