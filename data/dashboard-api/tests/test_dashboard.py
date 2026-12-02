"""The dashboard endpoints on a small Delta lake written on disk (same tables and types as the Spark job)."""

from datetime import date


def test_summary_of_today(client, token, lake):
    r = client.get("/v1/dashboard/summary", headers=token("analyst")).json()
    assert r["day"] == "2026-12-02"
    assert (r["orders_today"], r["revenue_today_cents"], r["average_basket_cents"]) == (3, 7500, 2500)
    assert r["stockout_rate"] == 0.25 and r["conversion_rate"] == 0.25 and r["abandoned_carts"] == 1
    assert r["data_as_of"].startswith("2026-12-02T11:00")


def test_summary_of_another_day_and_of_an_empty_day(client, token, lake):
    r = client.get("/v1/dashboard/summary?day=2026-12-01", headers=token("analyst")).json()
    assert r["orders_today"] == 4 and r["sessions"] is None
    empty = client.get("/v1/dashboard/summary?day=2026-11-01", headers=token("analyst")).json()
    assert empty["orders_today"] == 0 and empty["data_as_of"] is None


def test_daily_history_oldest_first(client, token, lake):
    r = client.get("/v1/dashboard/daily?days=7", headers=token("catalog_manager")).json()
    assert [d["day"] for d in r] == ["2026-12-01", "2026-12-02"]
    assert len(client.get("/v1/dashboard/daily?days=1", headers=token("analyst")).json()) == 1


def test_hourly_orders_has_24_points_in_paris_time(client, token, lake):
    r = client.get("/v1/dashboard/hourly-orders", headers=token("analyst")).json()
    assert len(r) == 24
    assert r[10] == {"hour": "2026-12-02T10:00:00+01:00", "orders": 2, "revenue_cents": 6500}
    assert r[15]["orders"] == 1 and r[3]["orders"] == 0


def test_top_products_with_names(client, token, lake):
    r = client.get("/v1/dashboard/top-products?limit=2", headers=token("analyst")).json()
    assert [(p["rank"], p["product_id"], p["product_name"]) for p in r] == [
        (1, 3, "Zowie EC2-CW"),
        (2, 1, "Logitech G Pro X Superlight"),
    ]


def test_low_stock_from_the_stock_api_with_names(client, token, lake):
    r = client.get("/v1/dashboard/low-stock", headers=token("logistics")).json()
    assert r[0] == {
        "product_id": 7,
        "product_name": "Pulsar X2",
        "warehouse_id": 1,
        "warehouse": "Paris Nord - Gonesse",
        "quantity": 0,
    }  # most urgent first
    assert r[1]["warehouse"] == "Marseille Vitrolles"


def test_warehouses_live_fill_and_units_shipped_today(client, token, lake):
    r = {w["warehouse"]: w for w in client.get("/v1/dashboard/warehouses", headers=token("logistics")).json()}
    assert r["Marseille Vitrolles"]["near_saturation"] is True
    assert r["Paris Nord - Gonesse"]["stored_units"] == 120  # live value, not the lake's 100
    assert r["Paris Nord - Gonesse"]["units_shipped_today"] == 12


def test_catalog_manager_cannot_see_warehouses(client, token, lake):
    assert client.get("/v1/dashboard/warehouses", headers=token("catalog_manager")).status_code == 403


def test_lake_not_run_yet_reads_as_empty(tmp_path):
    from app.repositories.lake_repository import LakeRepository

    repo = LakeRepository(root=str(tmp_path), storage_options={})
    assert repo.kpis(date(2026, 12, 2)) is None and repo.orders_hourly(date(2026, 12, 2)) == []


def test_stock_api_down_gives_503(client, token, lake):
    from app.main import app
    from app.routers.dashboard import get_dashboard_service
    from app.services.dashboard_service import DashboardService

    class DownStock:
        async def warehouses(self, token):
            from app.clients.resilience import CircuitOpen

            raise CircuitOpen("stock")

    app.dependency_overrides[get_dashboard_service] = lambda: DashboardService(lake, DownStock())
    assert client.get("/v1/dashboard/warehouses", headers=token("logistics")).status_code == 503


def test_services_health_status_rules():
    import asyncio

    from app.services.dashboard_service import DashboardService

    class FakeProm:
        data = {
            "up": {"auth-service:8000": 1, "orders-service:8000": 1, "stock-service:8000": 0},
            "rps": {"auth-service:8000": 2.0, "orders-service:8000": 1.0},
            "errors": {"orders-service:8000": 0.5},
            "p95": {"auth-service:8000": 0.042},
        }

        async def instant(self, name):
            return self.data[name]

    health = {h.service: h for h in asyncio.run(DashboardService(None, prometheus=FakeProm()).services_health())}
    assert health["auth-service"].status == "ok" and health["auth-service"].p95_latency_ms == 42.0
    assert health["orders-service"].status == "degraded" and health["orders-service"].error_rate == 0.5
    assert health["stock-service"].status == "down"
    assert health["payment-service"].status == "down"  # no metrics at all
