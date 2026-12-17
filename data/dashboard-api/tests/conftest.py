"""Préparation des tests de dashboard-api : variables d'environnement, une fabrique de tokens et un client HTTP de
test."""

import os
import sys
from pathlib import Path

import pytest

SERVICE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SERVICE_ROOT.parents[1]
sys.path.insert(0, str(SERVICE_ROOT))

os.environ.setdefault("JWT_SECRET", "test-secret-test-secret-test-secret-test-secret-123")
os.environ.setdefault("JWT_ISSUER", "market-auth")
os.environ.setdefault("LOG_FORMAT", "text")


@pytest.fixture
def token():
    from app.security import create_access_token

    def make(*roles: str, ttl_minutes: int = 15) -> dict:
        return {"Authorization": f"Bearer {create_access_token('1', list(roles), ttl_minutes)}"}

    return make


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


# ---------------------------------------------------------------- un petit lake, écrit en Delta sur disque


def write_consumption(root: Path) -> None:
    """Les 4 tables consumption, avec les mêmes colonnes et types que ceux écrits par Spark (partitionnées par jour)."""
    from datetime import date, datetime, timezone

    import pyarrow as pa
    from deltalake import write_deltalake

    utc = timezone.utc  # noqa: UP017
    d1, d0 = date(2026, 12, 2), date(2026, 12, 1)
    ts = pa.timestamp("us", tz="UTC")
    kpis = pa.table(
        {
            "day": pa.array([d0, d1]),
            "orders": pa.array([4, 3], pa.int64()),
            "orders_placed": pa.array([5, 4], pa.int64()),
            "revenue_cents": pa.array([10000, 7500], pa.int64()),
            "average_basket_cents": pa.array([2500, 2500], pa.int64()),
            "failed_payments": pa.array([1, 1], pa.int64()),
            "stockout_rate": pa.array([0.0, 0.25]),
            "sessions": pa.array([None, 4], pa.int64()),
            "conversion_rate": pa.array([None, 0.25]),
            "abandoned_carts": pa.array([None, 1], pa.int64()),
            "computed_at": pa.array([datetime(2026, 12, 2, 11, 0, tzinfo=utc)] * 2, ts),
        }
    )
    # les heures sont l'heure de Paris stockée dans une colonne typée UTC (from_utc_timestamp dans Spark)
    hourly = pa.table(
        {
            "hour": pa.array([datetime(2026, 12, 2, 10, 0, tzinfo=utc), datetime(2026, 12, 2, 15, 0, tzinfo=utc)], ts),
            "day": pa.array([d1, d1]),
            "orders": pa.array([2, 1], pa.int64()),
            "revenue_cents": pa.array([6500, 1000], pa.int64()),
        }
    )
    top = pa.table(
        {
            "day": pa.array([d1, d1, d1]),
            "product_id": pa.array([3, 1, 2], pa.int64()),
            "units": pa.array([1, 2, 1], pa.int64()),
            "revenue_cents": pa.array([4000, 2000, 500], pa.int64()),
            "rank": pa.array([1, 2, 3], pa.int32()),
        }
    )
    fill = pa.table(
        {
            "day": pa.array([d1, d1]),
            "warehouse_id": pa.array([1, 3], pa.int64()),
            "warehouse": pa.array(["Paris Nord - Gonesse", "Marseille Vitrolles"]),
            "units": pa.array([100, 50], pa.int64()),
            "capacity_units": pa.array([200, 52], pa.int64()),
            "fill_rate": pa.array([0.5, 0.96]),
            "near_saturation": pa.array([False, True]),
            "units_shipped": pa.array([12, 7], pa.int64()),
        }
    )
    # écrites par spark-alerts (streaming) : alertes et KPI par minute
    alerts = pa.table(
        {
            "alert_id": pa.array(
                ["warehouse_saturation:3:2026-12-02", "abandoned_cart:s1", "order_spike:2026-12-02T10:41"]
            ),
            "type": pa.array(["warehouse_saturation", "abandoned_cart", "order_spike"]),
            "severity": pa.array(["warning", "info", "critical"]),
            "message": pa.array(
                [
                    "Marseille Vitrolles is 93 % full",
                    "Customer 36 left 2 product(s) in the cart",
                    "750 checkouts and orders in one minute (threshold 200)",
                ]
            ),
            "at": pa.array([datetime(2026, 12, 2, h, m, tzinfo=utc) for h, m in ((9, 0), (10, 30), (10, 42))], ts),
            "window_start": pa.array([None, None, datetime(2026, 12, 2, 10, 41, tzinfo=utc)], ts),
            "window_end": pa.array([None, None, datetime(2026, 12, 2, 10, 42, tzinfo=utc)], ts),
            "context": pa.array(['{"warehouse_id":3,"fill_rate":0.93}', '{"customer_id":36}', None]),
            "detected_at": pa.array([datetime(2026, 12, 2, 9, 0, 1, tzinfo=utc)] * 3, ts),
            "latency_ms": pa.array([1000.0, 2500.0, 800.0]),
            "day": pa.array([d1, d1, d1]),
        }
    )
    counters = (
        "product_views",
        "add_to_cart",
        "checkouts",
        "orders",
        "revenue_cents",
        "payments",
        "payments_failed",
        "events",
    )
    minutes = pa.table(
        {
            "window_start": pa.array([datetime(2026, 12, 2, 10, m, tzinfo=utc) for m in (20, 50, 59)], ts),
            "window_end": pa.array(
                [datetime(2026, 12, 2, h, m, tzinfo=utc) for h, m in ((10, 21), (10, 51), (11, 0))], ts
            ),
            **{c: pa.array([1, 2, 3], pa.int64()) for c in counters},
            "avg_ingest_latency_ms": pa.array([12.0, 15.0, 9.0]),
            "max_ingest_latency_ms": pa.array([40.0, 51.0, 30.0]),
            "day": pa.array([d1, d1, d1]),
        }
    )
    # "souris similaires" du produit 1 : 2 puis 7 puis 3 (7 est archivé dans le faux catalogue)
    reasons = pa.list_(pa.string())
    similar = pa.table(
        {
            "day": pa.array([d1] * 4),
            "product_id": pa.array([1, 1, 1, 2], pa.int64()),
            "rank": pa.array([1, 2, 3, 1], pa.int32()),
            "similar_product_id": pa.array([2, 7, 3, 1], pa.int64()),
            "similar_name": pa.array(["old name of 2", "Pulsar X2", "Zowie EC2-CW", "Logitech G Pro X Superlight"]),
            "similar_brand": pa.array(["Razer", "Pulsar", "Zowie", "Logitech"]),
            "similar_price_cents": pa.array([15999, 8999, 6999, 14999], pa.int64()),
            "score": pa.array([0.82, 0.7, 0.55, 0.82]),
            "spec_score": pa.array([0.8, 0.9, 0.6, 0.8]),
            "view_score": pa.array([1.0, 0.4, 0.2, 1.0]),
            "purchase_score": pa.array([0.5, 0.0, 0.0, 0.5]),
            "co_views": pa.array([12, 3, 2, 12], pa.int64()),
            "co_purchases": pa.array([2, 0, 0, 2], pa.int64()),
            "reasons": pa.array(
                [["même connexion", "vues ensemble dans 12 sessions"], ["poids proche"], [], ["même connexion"]],
                reasons,
            ),
            "computed_at": pa.array([datetime(2026, 12, 2, 11, 0, tzinfo=utc)] * 4, ts),
        }
    )
    for name, table in {
        "product_similarity": similar,
        "kpis_daily": kpis,
        "orders_hourly": hourly,
        "top_products_daily": top,
        "warehouse_fill_daily": fill,
        "alerts": alerts,
        "realtime_kpis": minutes,
    }.items():
        write_deltalake(str(root / name), table, partition_by=["day"])


class FakeStock:
    async def low_stock(self, threshold, token):
        assert token, "the caller's token is forwarded"
        return [
            {"product_id": 2, "warehouse_id": 3, "quantity": 1},
            {"product_id": 7, "warehouse_id": 1, "quantity": 0},
        ]

    async def warehouses(self, token):
        return [
            {
                "id": 1,
                "name": "Paris Nord - Gonesse",
                "capacity_units": 200,
                "stored_units": 120,
                "fill_rate": 0.6,
                "status": "normal",
            },
            {
                "id": 3,
                "name": "Marseille Vitrolles",
                "capacity_units": 52,
                "stored_units": 50,
                "fill_rate": 0.96,
                "status": "near_saturation",
            },
        ]


class FakeCatalog:
    async def names(self, token):
        return {1: "Logitech G Pro X Superlight", 2: "Razer Viper V3 Pro", 3: "Zowie EC2-CW", 7: "Pulsar X2"}

    async def archived(self, token):
        return {7}


@pytest.fixture(scope="session")
def lake_root(tmp_path_factory):
    root = tmp_path_factory.mktemp("consumption")
    write_consumption(root)
    return root


@pytest.fixture
def lake(lake_root):
    """L'API lit le lake local, avec une fausse API Stock et un faux catalogue ; "maintenant" est le 2026-12-02 12:00 à
    Paris."""
    from datetime import datetime, timezone

    from app.main import app
    from app.repositories.lake_repository import LakeRepository
    from app.routers.dashboard import get_dashboard_service
    from app.services.dashboard_service import DashboardService

    now = datetime(2026, 12, 2, 11, 0, tzinfo=timezone.utc)  # noqa: UP017
    repo = LakeRepository(root=str(lake_root), storage_options={})
    app.dependency_overrides[get_dashboard_service] = lambda: DashboardService(
        repo, FakeStock(), FakeCatalog(), now=now
    )
    yield repo
    app.dependency_overrides.pop(get_dashboard_service, None)
