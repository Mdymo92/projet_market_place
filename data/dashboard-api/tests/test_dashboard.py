"""Les routes du dashboard sur un petit lake Delta écrit sur disque (mêmes tables et types que le job Spark)."""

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
    }  # les plus urgents d'abord
    assert r[1]["warehouse"] == "Marseille Vitrolles"


def test_warehouses_live_fill_and_units_shipped_today(client, token, lake):
    r = {w["warehouse"]: w for w in client.get("/v1/dashboard/warehouses", headers=token("logistics")).json()}
    assert r["Marseille Vitrolles"]["near_saturation"] is True
    assert r["Paris Nord - Gonesse"]["stored_units"] == 120  # valeur en direct, pas le 100 du lake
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
            "error_ratio": {"orders-service:8000": 0.5},
            "p95_ms": {"auth-service:8000": 42.0},
        }

        async def instant(self, name):
            return self.data[name]

    health = {h.service: h for h in asyncio.run(DashboardService(None, prometheus=FakeProm()).services_health())}
    assert health["auth-service"].status == "ok" and health["auth-service"].p95_latency_ms == 42.0
    assert health["orders-service"].status == "degraded" and health["orders-service"].error_rate == 0.5
    assert health["stock-service"].status == "down"
    assert health["payment-service"].status == "down"  # aucune métrique


def test_alerts_newest_first_with_context(client, token, lake):
    r = client.get("/v1/dashboard/alerts", headers=token("logistics")).json()
    assert [a["type"] for a in r] == ["order_spike", "abandoned_cart", "warehouse_saturation"]
    assert r[2]["context"] == {"warehouse_id": 3, "fill_rate": 0.93}
    only = client.get("/v1/dashboard/alerts?type=warehouse_saturation&limit=5", headers=token("analyst")).json()
    assert [a["alert_id"] for a in only] == ["warehouse_saturation:3:2026-12-02"]
    assert client.get("/v1/dashboard/alerts?type=meteor", headers=token("analyst")).status_code == 422


def test_realtime_last_minutes(client, token, lake):
    # "maintenant" est 11:00 UTC : les 15 dernières minutes contiennent les fenêtres de 10:50 et 10:59
    r = client.get("/v1/dashboard/realtime?minutes=15", headers=token("catalog_manager")).json()
    assert [m["window_start"][11:16] for m in r] == ["10:50", "10:59"]
    assert r[0]["max_ingest_latency_ms"] == 51.0


def test_alert_stream_sends_each_alert_once(client, token, lake):
    from app.main import app
    from app.routers.dashboard import get_alert_stream

    class FakeStream:
        async def alerts(self):
            for alert_id in ("low_stock:5:3:2026-12-02T10", "low_stock:5:3:2026-12-02T10", "abandoned_cart:s9"):
                yield {
                    "alert_id": alert_id,
                    "type": alert_id.split(":")[0],
                    "severity": "warning",
                    "message": "m",
                    "at": "2026-12-02T10:00:00Z",
                }

    app.dependency_overrides[get_alert_stream] = FakeStream
    try:
        with client.stream("GET", "/v1/dashboard/alerts/stream", headers=token("logistics")) as r:
            assert r.headers["content-type"].startswith("text/event-stream")
            body = "".join(r.iter_text())
    finally:
        app.dependency_overrides.pop(get_alert_stream, None)
    assert body.count("event: alert") == 2  # le doublon est écarté
    assert '"alert_id": "abandoned_cart:s9"' in body


def test_alert_stream_needs_an_ops_role(client, token):
    assert client.get("/v1/dashboard/alerts/stream", headers=token("catalog_manager")).status_code == 403


def test_sse_keeps_idle_connections_open():
    import asyncio

    from app.services.dashboard_service import DashboardService

    async def slow():
        await asyncio.sleep(0.05)
        yield {"alert_id": "a", "type": "low_stock"}

    async def collect():
        return [chunk async for chunk in DashboardService.sse(slow(), keep_alive_s=0.01)]

    chunks = asyncio.run(collect())
    assert chunks[0].startswith("retry:") and ": keep-alive\n\n" in chunks and chunks[-1].startswith("event: alert")


def test_kafka_alert_event_maps_to_the_dashboard_alert():
    from app.clients.alert_stream import to_alert

    message = {
        "event_id": "u",
        "event_type": "warehouse_saturation",
        "occurred_at": "2026-12-02T09:00:00.000Z",
        "producer": "spark-alerts",
        "payload": {
            "alert_id": "w:3",
            "severity": "warning",
            "message": "full",
            "window_start": None,
            "window_end": None,
            "context": {},
        },
    }
    assert to_alert(message) == {
        "alert_id": "w:3",
        "type": "warehouse_saturation",
        "severity": "warning",
        "message": "full",
        "at": "2026-12-02T09:00:00.000Z",
        "window_start": None,
        "window_end": None,
        "context": None,
    }


def test_concurrent_requests_read_a_table_once(lake_root, monkeypatch):
    # une page s'ouvre avec ~10 appels en même temps : chacun lisant toute la table des alertes dépassait les 256 Mo
    # du service
    import threading

    import deltalake

    from app.repositories.lake_repository import LakeRepository

    repo = LakeRepository(root=str(lake_root), storage_options={})
    opened, real = [], deltalake.DeltaTable

    def slow_table(*args, **kwargs):
        opened.append(args[0])
        threading.Event().wait(0.2)  # une lecture MinIO lente : les autres requêtes arrivent pendant ce temps
        return real(*args, **kwargs)

    monkeypatch.setattr(deltalake, "DeltaTable", slow_table)
    results = []
    threads = [threading.Thread(target=lambda: results.append(repo.alerts(20))) for _ in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(opened) == 1
    assert len(results) == 10 and all(r == results[0] for r in results) and len(results[0]) == 3
    assert [a["type"] for a in repo.alerts(1, "order_spike")] == ["order_spike"]


def test_similar_products_best_first_without_archived_ones(client, token, lake):
    r = client.get("/v1/dashboard/products/1/similar", headers=token("customer"))
    assert r.status_code == 200  # la boutique les montre : chaque rôle qui lit le catalogue
    body = r.json()
    assert body["product_id"] == 1 and body["data_as_of"].startswith("2026-12-02T11:00")
    # 7 a été archivé après le batch : écarté, et les rangs se resserrent
    assert [(p["rank"], p["product_id"]) for p in body["items"]] == [(1, 2), (2, 3)]
    first = body["items"][0]
    assert first["name"] == "Razer Viper V3 Pro"  # le nom du catalogue en direct plutôt que celui du lake
    assert first["reasons"] == ["même connexion", "vues ensemble dans 12 sessions"]
    assert (first["score"], first["co_views"], first["co_purchases"]) == (0.82, 12, 2)
    assert body["items"][1]["reasons"] == []


def test_similar_products_limit_and_unknown_product(client, token, lake):
    r = client.get("/v1/dashboard/products/1/similar?limit=1", headers=token("analyst")).json()
    assert len(r["items"]) == 1
    empty = client.get("/v1/dashboard/products/999/similar", headers=token("analyst")).json()
    assert empty == {"product_id": 999, "items": [], "data_as_of": None}
    assert client.get("/v1/dashboard/products/1/similar?limit=7", headers=token("analyst")).status_code == 422


def test_similar_products_need_a_token(client, lake):
    assert client.get("/v1/dashboard/products/1/similar").status_code == 401


def test_similar_products_when_the_catalog_is_down(lake_root):
    import asyncio

    import httpx

    from app.repositories.lake_repository import LakeRepository
    from app.services.dashboard_service import DashboardService

    class DownCatalog:
        async def names(self, token):
            raise httpx.ConnectError("down")

    service = DashboardService(LakeRepository(root=str(lake_root), storage_options={}), catalog=DownCatalog())
    r = asyncio.run(service.similar_products("t", 1))
    assert [p.product_id for p in r.items] == [2, 7, 3]  # la liste du lake telle quelle
    assert r.items[0].name == "old name of 2"
