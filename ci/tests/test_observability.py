"""Les KPI de performance sont définis une seule fois (observability/prometheus/kpis.yml) et chaque lecteur utilise ces
noms."""

import json
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
PROM = ROOT / "observability" / "prometheus"
DASHBOARDS = ROOT / "observability" / "grafana" / "dashboards"
# niveau:métrique:opération, la forme d'un nom de règle d'enregistrement
RECORDED = re.compile(r"\b[a-z_]+:[a-z0-9_]+:[a-z0-9_]+\b")


def recorded_names() -> set[str]:
    groups = yaml.safe_load((PROM / "kpis.yml").read_text())["groups"]
    return {r["record"] for g in groups for r in g["rules"]}


def test_kpi_rules_are_loaded_by_prometheus():
    config = yaml.safe_load((PROM / "prometheus.yml").read_text())
    assert "/etc/prometheus/kpis.yml" in config["rule_files"]
    names = [r["record"] for g in yaml.safe_load((PROM / "kpis.yml").read_text())["groups"] for r in g["rules"]]
    assert len(names) == len(set(names)), "a KPI is recorded twice"
    assert all(RECORDED.fullmatch(n) for n in names)


def test_grafana_and_alerts_only_use_defined_kpis():
    known = recorded_names()
    used: dict[str, set[str]] = {}
    for path in sorted(DASHBOARDS.glob("*.json")):
        dashboard = json.loads(path.read_text())
        exprs = [t["expr"] for p in dashboard["panels"] for t in p.get("targets", [])]
        used[path.name] = {n for e in exprs for n in RECORDED.findall(e)}
    used["alerts.yml"] = set(RECORDED.findall((PROM / "alerts.yml").read_text()))
    for where, names in used.items():
        assert names <= known, f"{where} reads KPIs that kpis.yml does not define: {sorted(names - known)}"
    assert len(used["kpis-performance.json"]) >= 15  # le tableau des KPI lit les règles, pas les métriques brutes


def test_kpi_dashboard_is_live_and_unique():
    uids = [json.loads(p.read_text())["uid"] for p in DASHBOARDS.glob("*.json")]
    assert len(uids) == len(set(uids))
    kpis = json.loads((DASHBOARDS / "kpis-performance.json").read_text())
    assert kpis["refresh"] == "5s" and kpis["uid"] == "market-kpis"


def test_role_dashboard_gives_each_role_of_the_brief_two_indicators():
    """Sujet, "Streaming et rôles" : garder au moins deux indicateurs par rôle sur le tableau Grafana."""
    dashboard = json.loads((DASHBOARDS / "roles.json").read_text())
    assert dashboard["uid"] == "market-roles" and dashboard["refresh"] == "5s"
    per_role: dict[str, list[str]] = {}
    role = None
    for panel in dashboard["panels"]:
        if panel["type"] == "row":
            role = panel["title"].split(" ")[0]
            continue
        per_role.setdefault(role, []).extend(t["expr"] for t in panel.get("targets", []))
    assert set(per_role) == {"service_account", "admin", "logistics", "analyst", "catalog_manager"}
    known = recorded_names()
    for name, exprs in per_role.items():
        assert len(exprs) >= 2, f"{name} has fewer than two indicators"
        assert all(RECORDED.fullmatch(e) and e in known for e in exprs), f"{name} reads raw metrics: {exprs}"
