"""Catalogue de données (data/lake/catalogue) : une fiche pour chaque table du lake écrite par les jobs, aucune pour
une table qu'aucun job n'écrit."""

import importlib.util
import re

from conftest import ROOT

JOBS = ROOT / "data/spark/jobs"
CATALOG = ROOT / "data/lake/catalogue"
ZONES = ("raw", "staging", "quarantine", "curated", "consumption")
TABLE_PATH = re.compile(r"`((?:" + "|".join(ZONES) + r")/[a-z_/]+)`")


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, JOBS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # pyspark n'est importé que dans main()
    return module


def written_tables() -> set[str]:
    """Chaque chemin de table Delta écrit par les jobs, lu depuis leurs constantes (sans s3a://)."""
    extract, staging = load("batch_postgres_to_raw"), load("raw_to_staging")
    mongo = load("batch_mongo_to_raw")
    curated, consumption = load("staging_to_curated"), load("curated_to_consumption")
    streaming = load("streaming_alerts")
    # kafka_to_raw importe pyspark en haut du fichier : lire sa constante depuis la source
    kafka_raw = re.search(r'RAW_PATH = "s3a://([^"]+)"', (JOBS / "kafka_to_raw.py").read_text(encoding="utf-8"))

    def strip(path: str) -> str:
        return path.removeprefix("s3a://")

    tables = {kafka_raw.group(1), strip(extract.RUNS_PATH), strip(staging.RUNS_PATH)}
    tables |= {strip(extract.raw_path(s, t)) for s, t in extract.TABLES}
    tables |= {strip(mongo.RUNS_PATH)} | {strip(mongo.raw_path(c)) for c in mongo.COLLECTIONS}
    for zone in ("staging", "quarantine"):
        tables |= {f"{zone}/events/{topic}" for topic in staging.TOPIC_CONTRACTS}
        tables |= {f"{zone}/postgres/{s}/{t}" for s, t in staging.TABLE_RULES}
        tables |= {f"{zone}/mongo/{c}" for c in mongo.COLLECTIONS}
    tables |= {f"curated/{name}" for name in curated.TABLES}
    tables |= {f"consumption/{name}" for name in consumption.TABLES}
    tables |= {strip(streaming.KPIS_PATH), strip(streaming.ALERTS_PATH)}
    return tables


def documented_tables() -> set[str]:
    text = "\n".join(p.read_text(encoding="utf-8") for p in sorted(CATALOG.glob("*.md")))
    return set(TABLE_PATH.findall(text))


def test_every_written_table_has_a_sheet():
    missing = written_tables() - documented_tables()
    assert not missing, f"tables without a sheet in data/lake/catalogue: {sorted(missing)}"


def test_no_sheet_for_a_table_no_job_writes():
    unknown = documented_tables() - written_tables()
    assert not unknown, f"sheets for tables no job writes: {sorted(unknown)}"


def test_zone_files_exist():
    for zone in ZONES:
        assert (CATALOG / f"{zone}.md").exists()
