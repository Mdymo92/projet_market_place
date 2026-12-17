"""Logique métier du dashboard (responsable : Ilyes) : assemble les données du lake, de l'API Stock, du catalogue et de
Prometheus.

- KPI, heures, top produits : zone consumption du lake (batch, `data_as_of` dit la fraîcheur)
- stock bas, remplissage des entrepôts : API Stock, en direct (slide 6 : jamais les tables de stock), appelée avec
  le token de l'appelant
- noms des produits : catalogue ; s'il est tombé, les chiffres restent affichés, sans les noms
- santé des services : Prometheus
"""

import asyncio
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx

from app.clients.catalog_client import CatalogClient
from app.clients.prometheus_client import PrometheusClient
from app.clients.resilience import CircuitOpen
from app.clients.stock_client import StockClient
from app.core.config import get_settings
from app.exceptions import DependencyUnavailable
from app.repositories.lake_repository import LakeRepository
from app.schemas.dashboard import (
    Alert,
    HourPoint,
    Indicator,
    LowStockLine,
    MinuteKpis,
    Performance,
    ServiceHealth,
    SimilarProduct,
    SimilarProducts,
    Summary,
    TopProduct,
    WarehouseLine,
)

DOWN_ERRORS = (CircuitOpen, httpx.HTTPError)
DEGRADED_ERROR_RATE = 0.05  # plus de 5 % des réponses en 5xx
DEGRADED_P95_MS = 1000.0
KEEP_ALIVE_S = 15.0


@dataclass(frozen=True)
class KpiDefinition:
    """Un KPI de performance de l'onglet 5 : une règle d'enregistrement de observability/prometheus/kpis.yml et son
    objectif."""

    id: str
    label: str
    group: str  # débit, latence, santé
    unit: str  # par_s, ms, s, nombre, ratio
    expr: str
    objective: float | None = None  # valeur maximale autorisée ; None = suivi sans seuil
    # pas de valeur = aucune requête dans la minute (un p95 ou un ratio de rien vaut NaN dans Prometheus) : affiché 0
    zero_when_idle: bool = False


# Objectifs et leurs raisons : docs/performance.md, section "Suivi en direct".
PERFORMANCE_KPIS = [
    KpiDefinition(
        "gateway_rps", "Requêtes par seconde à travers Kong", "throughput", "per_s", "market:gateway_requests:rate1m"
    ),
    KpiDefinition(
        "orders_per_s", "Commandes passées par seconde", "throughput", "per_s", "market:orders_created:rate1m"
    ),
    KpiDefinition(
        "kafka_msgs_per_s", "Messages Kafka par seconde", "throughput", "per_s", "market:kafka_messages:rate1m"
    ),
    KpiDefinition(
        "orders_p95_ms",
        "Commande (Saga complet), p95",
        "latency",
        "ms",
        "market:orders_latency_ms:p95_1m",
        1000,
        zero_when_idle=True,
    ),
    KpiDefinition("reads_p95_ms", "Lectures des services, p95", "latency", "ms", "market:reads_latency_ms:p95_1m", 500),
    KpiDefinition(
        "gateway_p95_ms", "Réponse à travers Kong, p95", "latency", "ms", "market:gateway_latency_ms:p95_1m", 1000
    ),
    KpiDefinition(
        "ingest_latency_ms",
        "Événement → Kafka, max par minute",
        "latency",
        "ms",
        "market:pipeline_ingest_latency_ms:max",
        1000,
    ),
    KpiDefinition(
        "error_ratio",
        "Réponses en erreur (5xx)",
        "health",
        "ratio",
        "market:http_errors:ratio_rate1m",
        0.01,
        zero_when_idle=True,
    ),
    # messages pas encore lus, en secondes de trafic (consumer groups et requêtes Spark, voir kpis.yml)
    KpiDefinition("kafka_lag", "Retard des consommateurs Kafka", "health", "s", "market:kafka_lag_seconds:max", 60),
    KpiDefinition(
        "outbox_pending", "Événements en attente dans les outbox", "health", "count", "market:outbox_pending:sum"
    ),
    KpiDefinition(
        "stream_freshness_s",
        "Âge de la dernière minute temps réel",
        "health",
        "s",
        "market:pipeline_freshness_seconds:max",
        90,
    ),
]


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 4 if abs(value) < 1 else 1)


def wall_clock(ts: datetime) -> datetime:
    """Le lake stocke les heures de Paris dans une colonne typée UTC : relire l'heure telle quelle."""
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
        if row is None:  # aucune commande ce jour-là, ou le lake n'a pas encore tourné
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
        """Toujours 24 points (0 pour les heures sans commande), pour que le graphique n'ait pas de trous."""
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
            return {}  # des chiffres sans noms plutôt que pas de chiffres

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

    async def similar_products(self, token: str, product_id: int, limit: int = 4) -> SimilarProducts:
        """Les "souris similaires" du lake, moins les produits archivés depuis le dernier batch (catalogue en direct).
        Si le catalogue est injoignable, la liste du lake est montrée telle quelle : une suggestion, pas une vente."""
        rows = self.lake.similar_products(product_id)
        if rows and self.catalog is not None:
            try:
                names = await self.catalog.names(token)
                archived = await self.catalog.archived(token)
            except (*DOWN_ERRORS, KeyError, TypeError):
                names, archived = {}, set()
            rows = [
                r | {"similar_name": names.get(r["similar_product_id"], r["similar_name"])}
                for r in rows
                if r["similar_product_id"] not in archived and (not names or r["similar_product_id"] in names)
            ]
        items = [
            SimilarProduct(
                rank=rank,
                product_id=r["similar_product_id"],
                name=r["similar_name"],
                brand=r["similar_brand"],
                price_cents=r["similar_price_cents"],
                reasons=r["reasons"] or [],
                **{
                    k: r[k] for k in ("score", "spec_score", "view_score", "purchase_score", "co_views", "co_purchases")
                },
            )
            for rank, r in enumerate(rows[:limit], 1)
        ]
        return SimilarProducts(
            product_id=product_id, items=items, data_as_of=max((r["computed_at"] for r in rows), default=None)
        )

    # ------------------------------------------------------------ API Stock (en direct)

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
            up, rps, errors, p95 = [await self.prometheus.instant(q) for q in ("up", "rps", "error_ratio", "p95_ms")]
        except DOWN_ERRORS as exc:
            raise DependencyUnavailable("prometheus unavailable, retry later") from exc
        out = []
        for instance in get_settings().services:
            rate = rps.get(instance)
            error_rate = errors.get(instance, 0.0) if rate else None
            p95_ms = p95.get(instance)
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

    async def performance(self, minutes: int) -> Performance:
        """Les KPI de PERFORMANCE_KPIS sur les `minutes` dernières, sur une même grille de temps (environ 120
        points)."""
        step = max(15, minutes * 60 // 120)
        end = int(self.now().timestamp())  # le dernier point est maintenant : la valeur affichée est la valeur actuelle
        start = end - minutes * 60
        grid = list(range(start, end + 1, step))
        as_dt = [datetime.fromtimestamp(t, timezone.utc) for t in grid]  # noqa: UP017
        try:
            ranges = await asyncio.gather(
                *(self.prometheus.range(k.expr, as_dt[0], as_dt[-1], step) for k in PERFORMANCE_KPIS)
            )
        except DOWN_ERRORS as exc:
            raise DependencyUnavailable("prometheus unavailable, retry later") from exc
        indicators = []
        for kpi, points in zip(PERFORMANCE_KPIS, ranges, strict=True):
            values = [_round(points.get(t)) for t in grid]
            if kpi.zero_when_idle:
                values = [0.0 if v is None else v for v in values]
            value = values[-1]
            ok = None if kpi.objective is None or value is None else value <= kpi.objective
            indicators.append(
                Indicator(
                    id=kpi.id,
                    label=kpi.label,
                    group=kpi.group,
                    unit=kpi.unit,
                    objective=kpi.objective,
                    value=value,
                    ok=ok,
                    values=values,
                )
            )
        return Performance(minutes=minutes, step_s=step, times=as_dt, indicators=indicators)

    # ------------------------------------------------------------ streaming (spark-alerts)

    def alerts(self, limit: int, alert_type: str | None = None) -> list[Alert]:
        return [Alert(**{k: r.get(k) for k in Alert.model_fields}) for r in self.lake.alerts(limit, alert_type)]

    def realtime(self, minutes: int) -> list[MinuteKpis]:
        rows = self.lake.realtime_since_minutes(self.now(), minutes)
        return [MinuteKpis(**{k: r.get(k) for k in MinuteKpis.model_fields}) for r in rows]

    @staticmethod
    async def sse(alerts: AsyncIterator[dict], keep_alive_s: float = KEEP_ALIVE_S) -> AsyncIterator[str]:
        """Alertes -> Server-Sent Events. Un même alert_id reçu deux fois est envoyé une fois ; un commentaire garde
        ouverts les proxys inactifs."""
        seen: set[str] = set()
        iterator = alerts.__aiter__()
        yield "retry: 3000\n\n"
        pending = None
        try:
            while True:
                # attendre la prochaine alerte sans l'annuler (une lecture Kafka annulée fermerait le consumer)
                pending = pending or asyncio.ensure_future(iterator.__anext__())
                done, _ = await asyncio.wait({pending}, timeout=keep_alive_s)
                if not done:
                    yield ": keep-alive\n\n"
                    continue
                task, pending = pending, None
                try:
                    alert = task.result()
                except StopAsyncIteration:
                    return
                if alert["alert_id"] in seen:
                    continue
                seen.add(alert["alert_id"])
                yield f"event: alert\ndata: {json.dumps(alert)}\n\n"
        finally:  # le navigateur est parti : arrêter d'abord la lecture en cours, puis fermer le consumer Kafka
            if pending is not None:
                pending.cancel()
                await asyncio.gather(pending, return_exceptions=True)
            if hasattr(iterator, "aclose"):
                await iterator.aclose()
