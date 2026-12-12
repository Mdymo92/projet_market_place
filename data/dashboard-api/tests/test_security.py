def test_summary_needs_a_token(client):
    assert client.get("/v1/dashboard/summary").status_code == 401


def test_catalog_manager_sees_kpis_but_not_alerts(client, token, lake):
    assert client.get("/v1/dashboard/summary", headers=token("catalog_manager")).status_code == 200  # RBAC passed
    assert client.get("/v1/dashboard/alerts", headers=token("catalog_manager")).status_code == 403


def test_only_admin_sees_services_health(client, token):
    assert client.get("/v1/dashboard/services-health", headers=token("analyst")).status_code == 403
