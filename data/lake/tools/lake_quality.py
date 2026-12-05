"""Data quality report of the lake (docs/qualite-donnees.md), in Markdown, from what the staging job recorded.

- objectives: no row lost (read = valid + quarantined + duplicates), every source staged, rejection rate per
  table under 5 %, last staging run under 24 h old, no email or name in staging or quarantine
- last run of raw_to_staging: rows read, valid, written, quarantined and duplicates of each table (staging/_runs)
- reasons for rejection: rows per failed check in each quarantine table, with an example
- trend over the last 10 runs

Runs in the dashboard-api container, which has deltalake and the MinIO keys:
  docker compose exec -T dashboard-api python - < data/lake/tools/lake_quality.py > rapport-qualite.md
PowerShell:
  Get-Content data/lake/tools/lake_quality.py | docker compose exec -T dashboard-api python - |
    Out-File -Encoding utf8 rapport-qualite.md
With --check (smoke test) it exits 1 when an objective is missed.
"""

import sys
from collections import Counter
from datetime import UTC, datetime

# the datasets raw_to_staging.py writes (ci/tests/test_lake_quality.py checks this list against the job)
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
MAX_REJECT_RATE = 0.05  # above this, a source is broken (contract changed, bug), not an isolated bad row
MAX_AGE_HOURS = 24  # the batch chain runs once a day
LAST_RUNS = 10
# personal data stays in raw: these tables must hold email_hash, never the email or the name
PII_TABLES = ["staging/postgres/orders/customers", "quarantine/postgres/orders/customers"]
PII_FORBIDDEN = {"email", "name"}
EXAMPLE_CHARS = 90


# ---------------------------------------------------------------- pure functions (tested in ci/tests)


def naive_utc(t: datetime) -> datetime:
    """deltalake gives Delta `timestamp` columns with their UTC zone: drop it to compare with naive UTC times."""
    return t.astimezone(UTC).replace(tzinfo=None) if t.tzinfo else t


def latest_run(runs: list[dict]) -> list[dict]:
    """Rows of the newest run of staging/_runs, in the order of DATASETS."""
    if not runs:
        return []
    newest = max(runs, key=lambda r: r["run_at"])["run_id"]
    rows = [r for r in runs if r["run_id"] == newest]
    order = {d: i for i, d in enumerate(DATASETS)}
    return sorted(rows, key=lambda r: order.get(r["dataset"], len(order)))


def reject_rate(read: int, quarantined: int) -> float:
    return quarantined / read if read else 0.0


def balanced(r: dict) -> bool:
    """No row lost: every row read is valid, in quarantine or a dropped duplicate."""
    return r["rows_read"] == r["rows_valid"] + r["rows_quarantined"] + (r["duplicates_dropped"] or 0)


def example(row: dict) -> str:
    """What a person needs to find the row again: the Kafka message, the Mongo document, or the keys."""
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
    """(failed check, rows, example) per reason, most frequent first. Event quarantines keep every rejected
    message once (MERGE on its Kafka position); snapshot quarantines keep one copy a day: only the newest counts."""
    if rows and not dataset.startswith("events/") and "snapshot_date" in rows[0]:
        newest = max(r["snapshot_date"] for r in rows)
        rows = [r for r in rows if r["snapshot_date"] == newest]
    counts: Counter = Counter()
    examples: dict[str, tuple[int, str]] = {}  # reason -> (failed checks of the example, example)
    for r in rows:
        reasons = r.get("reasons") or []
        for reason in reasons:
            counts[reason] += 1
            # the clearest example fails this check and as few others as possible (a cut JSON fails them all)
            if reason not in examples or len(reasons) < examples[reason][0]:
                examples[reason] = (len(reasons), example(r))
    return [(reason, n, examples[reason][1]) for reason, n in sorted(counts.items(), key=lambda x: (-x[1], x[0]))]


def objectives(last: list[dict], now: datetime, pii_columns: dict[str, list[str] | None]) -> list[tuple]:
    """(number, objective, met, detail). `now` and the run times are naive UTC, as stored in the lake."""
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
            continue  # table not written yet (an empty quarantine is never created)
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
    """The whole report in Markdown, and whether every objective is met."""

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


# ---------------------------------------------------------------- IO (Delta on MinIO)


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
        except Exception:  # not written yet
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
    now = datetime.now(UTC).replace(tzinfo=None)  # the lake stores UTC timestamps without zone
    report, ok = render(runs, quarantine, pii, now, ZoneInfo(s.lake_tz))
    print(report)
    return 0 if ok or "--check" not in argv else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
