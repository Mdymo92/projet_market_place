"""Rapport qualité des données du lake (docs/qualite-donnees.md), en Markdown, à partir de ce que le job staging a
enregistré.

- objectifs : aucune ligne perdue (lues = valides + en quarantaine + doublons), chaque source passée en staging,
  taux de rejet par
  table sous 5 %, dernier lancement de staging de moins de 24 h, ni email ni nom dans staging ou quarantine
- dernier lancement de raw_to_staging : lignes lues, valides, écrites, en quarantaine et doublons de chaque table
  (staging/_runs)
- raisons de rejet : lignes par contrôle échoué dans chaque table de quarantaine, avec un exemple
- tendance sur les 10 derniers lancements

Tourne dans le conteneur dashboard-api, qui a deltalake et les clés MinIO :
  docker compose exec -T dashboard-api python - < data/lake/tools/lake_quality.py > rapport-qualite.md
PowerShell :
  Get-Content data/lake/tools/lake_quality.py | docker compose exec -T dashboard-api python - |
    Out-File -Encoding utf8 rapport-qualite.md
Avec --check (smoke test), sort en 1 quand un objectif est manqué.
"""

import sys
from collections import Counter
from datetime import UTC, datetime

# les jeux de données écrits par raw_to_staging.py (ci/tests/test_lake_quality.py compare cette liste au job)
TOPICS = ["clicks", "orders", "payments", "inventory", "shipments", "product_updated"]
TABLES = [
    "orders/customers",
    "orders/orders",
    "orders/order_items",
    "orders/saga_log",
    "inventory/warehouses",
    "inventory/stock",
    "inventory/reservations",
    "payments/payments",
]
DATASETS = [f"events/{t}" for t in TOPICS] + [f"postgres/{t}" for t in TABLES] + ["mongo/catalog"]
MAX_REJECT_RATE = 0.05  # au-delà, une source est cassée (contrat changé, bug), ce n'est plus une mauvaise ligne isolée
MAX_AGE_HOURS = 24  # la chaîne batch tourne une fois par jour
LAST_RUNS = 10
# les données personnelles restent dans raw : ces tables doivent contenir email_hash, jamais l'email ni le nom
PII_TABLES = ["staging/postgres/orders/customers", "quarantine/postgres/orders/customers"]
PII_FORBIDDEN = {"email", "name"}
EXAMPLE_CHARS = 90


# ---------------------------------------------------------------- fonctions pures (testées dans ci/tests)


def naive_utc(t: datetime) -> datetime:
    """deltalake donne les colonnes Delta `timestamp` avec leur fuseau UTC : le retirer pour comparer avec des heures
    UTC naïves."""
    return t.astimezone(UTC).replace(tzinfo=None) if t.tzinfo else t


def latest_run(runs: list[dict]) -> list[dict]:
    """Lignes du lancement le plus récent de staging/_runs, dans l'ordre de DATASETS."""
    if not runs:
        return []
    newest = max(runs, key=lambda r: r["run_at"])["run_id"]
    rows = [r for r in runs if r["run_id"] == newest]
    order = {d: i for i, d in enumerate(DATASETS)}
    return sorted(rows, key=lambda r: order.get(r["dataset"], len(order)))


def reject_rate(read: int, quarantined: int) -> float:
    return quarantined / read if read else 0.0


def balanced(r: dict) -> bool:
    """Aucune ligne perdue : chaque ligne lue est valide, en quarantaine ou un doublon écarté."""
    return r["rows_read"] == r["rows_valid"] + r["rows_quarantined"] + (r["duplicates_dropped"] or 0)


def example(row: dict) -> str:
    """Ce qu'il faut à une personne pour retrouver la ligne : le message Kafka, le document Mongo, ou les clés."""
    if row.get("value") is not None:
        text = row["value"]
    elif row.get("document") is not None:
        text = row["document"]
    else:
        skip = {"reasons", "snapshot_date", "ingest_date"}
        cols = [k for k in row if not k.startswith("_") and k not in skip][:3]
        text = ", ".join(f"{k}={row[k]}" for k in cols)
    text = " ".join(str(text).split()).replace("|", "\\|").replace("`", "'")
    return text if len(text) <= EXAMPLE_CHARS else text[: EXAMPLE_CHARS - 1] + "…"


def reasons_of(dataset: str, rows: list[dict]) -> list[tuple[str, int, str]]:
    """(contrôle échoué, lignes, exemple) par raison, les plus fréquentes d'abord. Les quarantaines d'événements
    gardent chaque message
    rejeté une fois (MERGE sur sa position Kafka) ; les quarantaines de snapshots gardent une copie par jour : seule
    la plus récente compte."""
    if rows and not dataset.startswith("events/") and "snapshot_date" in rows[0]:
        newest = max(r["snapshot_date"] for r in rows)
        rows = [r for r in rows if r["snapshot_date"] == newest]
    counts: Counter = Counter()
    examples: dict[str, tuple[int, str]] = {}  # raison -> (contrôles échoués de l'exemple, exemple)
    for r in rows:
        reasons = r.get("reasons") or []
        for reason in reasons:
            counts[reason] += 1
            # l'exemple le plus clair échoue à ce contrôle et au moins d'autres possible (un JSON tronqué les échoue
            # tous)
            if reason not in examples or len(reasons) < examples[reason][0]:
                examples[reason] = (len(reasons), example(r))
    return [(reason, n, examples[reason][1]) for reason, n in sorted(counts.items(), key=lambda x: (-x[1], x[0]))]


def objectives(last: list[dict], now: datetime, pii_columns: dict[str, list[str] | None]) -> list[tuple]:
    """(numéro, objectif, atteint, détail). `now` et les heures de lancement sont en UTC naïf, comme stockées dans le
    lake."""
    result = []
    lost = [r["dataset"] for r in last if not balanced(r)]
    result.append(
        (
            "Q1",
            "Aucune ligne perdue : lues = valides + quarantaine + doublons, pour chaque table",
            bool(last) and not lost,
            "aucun lancement" if not last else (f"vérifié sur {len(last)} tables" if not lost else ", ".join(lost)),
        )
    )
    missing = [d for d in DATASETS if d not in {r["dataset"] for r in last}]
    result.append(
        (
            "Q2",
            f"Toutes les sources passent en staging ({len(DATASETS)} tables)",
            not missing,
            f"{len(DATASETS) - len(missing)}/{len(DATASETS)} tables"
            + (" ; absentes : " + ", ".join(missing) if missing else ""),
        )
    )
    worst = max(last, key=lambda r: reject_rate(r["rows_read"], r["rows_quarantined"]), default=None)
    worst_rate = reject_rate(worst["rows_read"], worst["rows_quarantined"]) if worst else 0.0
    result.append(
        (
            "Q3",
            f"Taux de rejet au plus {MAX_REJECT_RATE * 100:.0f} % pour chaque table",
            bool(last) and worst_rate <= MAX_REJECT_RATE,
            f"le plus haut : {worst['dataset']} {pct(worst_rate)}" if worst else "aucun lancement",
        )
    )
    age = (now - last[0]["run_at"]).total_seconds() / 3600 if last else None
    result.append(
        (
            "Q4",
            f"Dernier passage en staging il y a moins de {MAX_AGE_HOURS} h",
            age is not None and age < MAX_AGE_HOURS,
            f"il y a {age:.1f} h".replace(".", ",") if age is not None else "aucun lancement",
        )
    )
    leaks = []
    for table, cols in pii_columns.items():
        if cols is None:
            continue  # table pas encore écrite (une quarantaine vide n'est jamais créée)
        leaks += [f"{table}.{c}" for c in sorted(PII_FORBIDDEN & set(cols))]
        if table.startswith("staging/") and "email_hash" not in cols:
            leaks.append(f"{table} sans email_hash")
    checked = [t for t, c in pii_columns.items() if c is not None]
    where = "vérifié sur " + ", ".join(f"`{t}`" for t in checked) if checked else "aucune table"
    result.append(
        (
            "Q5",
            "Pas d'email ni de nom en staging ni en quarantaine (seulement `email_hash`)",
            bool(checked) and not leaks,
            ", ".join(leaks) if leaks else where,
        )
    )
    return result


def pct(x: float) -> str:
    return f"{x * 100:.2f} %".replace(".", ",")


def num(n: int | None) -> str:
    return "-" if n is None else f"{n:,}".replace(",", " ")


def render(runs: list[dict], quarantine: dict[str, list], pii_columns: dict, now: datetime, tz) -> tuple[str, bool]:
    """Tout le rapport en Markdown, et si chaque objectif est atteint."""

    def local(t: datetime) -> str:
        return t.replace(tzinfo=UTC).astimezone(tz).strftime("%d/%m/%Y %H:%M")

    runs = [{**r, "run_at": naive_utc(r["run_at"])} for r in runs]
    last = latest_run(runs)
    goals = objectives(last, now, pii_columns)
    met = sum(1 for g in goals if g[2])
    out = [
        "# Rapport qualité des données du lake",
        "",
        f"Généré le {local(now)} (heure de Paris) à partir de `staging/_runs` et des tables `quarantine/…`, "
        "par `data/lake/tools/lake_quality.py`. Les règles et la façon de lire ce rapport sont dans "
        "`docs/qualite-donnees.md`.",
        "",
        "## Objectifs",
        "",
        "| # | Objectif | Atteint | Détail |",
        "| --- | --- | --- | --- |",
        *[f"| {n} | {label} | {'oui' if ok else '**non**'} | {detail} |" for n, label, ok, detail in goals],
        "",
        f"**Objectifs atteints : {met}/{len(goals)}**",
        "",
    ]

    if last:
        out += [
            f"## Dernier passage en staging : {local(last[0]['run_at'])}",
            "",
            f"Lancement `{last[0]['run_id']}`. *Lues* : lignes lues dans raw (pour une copie PostgreSQL ou MongoDB, "
            "la dernière copie du jour). *Écrites* : lignes réellement ajoutées à staging (un événement relu par "
            "le lancement suivant est encore valide, mais n'est pas écrit deux fois).",
            "",
            "| Table | Lues | Valides | Écrites | Quarantaine | Doublons | Taux de rejet | Rien de perdu |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
        ]
        for r in last:
            out.append(
                f"| `{r['dataset']}` | {num(r['rows_read'])} | {num(r['rows_valid'])} | {num(r.get('rows_written'))} "
                f"| {num(r['rows_quarantined'])} | {num(r['duplicates_dropped'])} "
                f"| {pct(reject_rate(r['rows_read'], r['rows_quarantined']))} | {'oui' if balanced(r) else '**non**'} |"
            )
        keys = ("rows_read", "rows_valid", "rows_quarantined", "duplicates_dropped")
        tot = {k: sum(r[k] or 0 for r in last) for k in keys}
        written = sum(r.get("rows_written") or 0 for r in last)
        out += [
            f"| **Total** | **{num(tot['rows_read'])}** | **{num(tot['rows_valid'])}** | **{num(written)}** "
            f"| **{num(tot['rows_quarantined'])}** | **{num(tot['duplicates_dropped'])}** "
            f"| **{pct(reject_rate(tot['rows_read'], tot['rows_quarantined']))}** | |",
            "",
        ]
    else:
        out += ["## Dernier passage en staging", "", "Aucun lancement de `raw_to_staging` dans `staging/_runs`.", ""]

    out += [
        "## Motifs de rejet",
        "",
        "Contenu des tables de quarantaine : pour les événements, tous les messages refusés depuis le début ; "
        "pour les copies PostgreSQL et MongoDB, la copie du jour la plus récente. Une ligne qui rate plusieurs "
        "contrôles compte pour chacun.",
        "",
    ]
    reason_rows = [(d, *x) for d in DATASETS for x in reasons_of(d, quarantine.get(d, []))]
    if reason_rows:
        out += ["| Table | Contrôle raté | Lignes | Exemple |", "| --- | --- | ---: | --- |"]
        out += [f"| `{d}` | `{reason}` | {num(n)} | `{ex}` |" for d, reason, n, ex in reason_rows]
        totals = {d: len(rows) for d, rows in quarantine.items() if rows}
        per_table = ", ".join(f"`{d}` {num(n)}" for d, n in totals.items())
        out += ["", f"Lignes en quarantaine par table : {per_table}."]
    else:
        out.append("Aucune ligne en quarantaine.")
    out.append("")

    by_run: dict[str, list[dict]] = {}
    for r in runs:
        by_run.setdefault(r["run_id"], []).append(r)
    recent = sorted(by_run.values(), key=lambda rs: rs[0]["run_at"])[-LAST_RUNS:]
    if recent:
        out += [
            f"## Évolution sur les {len(recent)} derniers lancements" if len(recent) > 1 else "## Évolution",
            "",
            "| Lancement | Tables | Lues | Valides | Quarantaine | Doublons | Taux de rejet |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
        for rs in recent:
            read, bad = sum(r["rows_read"] for r in rs), sum(r["rows_quarantined"] for r in rs)
            out.append(
                f"| {local(rs[0]['run_at'])} | {len(rs)} | {num(read)} | {num(sum(r['rows_valid'] for r in rs))} "
                f"| {num(bad)} | {num(sum(r['duplicates_dropped'] or 0 for r in rs))} | {pct(reject_rate(read, bad))} |"
            )
        out.append("")
    return "\n".join(out), met == len(goals)


# ---------------------------------------------------------------- E/S (Delta sur MinIO)


def main(argv: list[str]) -> int:
    from zoneinfo import ZoneInfo

    from deltalake import DeltaTable

    from app.core.config import get_settings

    s = get_settings()
    options = {
        "AWS_ENDPOINT_URL": s.s3_endpoint,
        "AWS_ACCESS_KEY_ID": s.s3_access_key,
        "AWS_SECRET_ACCESS_KEY": s.s3_secret_key,
        "AWS_REGION": "us-east-1",
        "AWS_ALLOW_HTTP": "true",
    }

    def table(path: str):
        try:
            return DeltaTable(f"s3://{path}", storage_options=options)
        except Exception:  # pas encore écrite
            return None

    def rows(path: str) -> list[dict]:
        t = table(path)
        return t.to_pyarrow_table().to_pylist() if t else []

    def columns(path: str) -> list[str] | None:
        t = table(path)
        return [f.name for f in t.schema().fields] if t else None

    runs = rows("staging/_runs")
    quarantine = {d: rows(f"quarantine/{d}") for d in DATASETS}
    pii = {p: columns(p) for p in PII_TABLES}
    now = datetime.now(UTC).replace(tzinfo=None)  # le lake stocke des timestamps UTC sans fuseau
    report, ok = render(runs, quarantine, pii, now, ZoneInfo(s.lake_tz))
    print(report)
    return 0 if ok or "--check" not in argv else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
