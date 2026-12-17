"""Jobs du lake : les parties qui n'ont pas besoin de Spark (quelles tables, quel rôle, où elles arrivent)."""

import importlib.util
import re

import pytest

from conftest import ROOT

JOBS = ROOT / "data/spark/jobs"


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, JOBS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # pyspark n'est importé que dans main()
    return module


batch = load("batch_postgres_to_raw")
MIGRATIONS = "\n".join(p.read_text(encoding="utf-8") for p in ROOT.glob("services/*/alembic/versions/*.py"))
SCHEMAS_SQL = (ROOT / "db/postgres/init/01_schemas.sql").read_text(encoding="utf-8")


def test_never_extracts_auth_or_technical_tables():
    schemas = {schema for schema, _ in batch.TABLES}
    assert schemas <= batch.READABLE_SCHEMAS
    assert "auth" not in schemas
    assert ("orders", "idempotency_keys") not in batch.TABLES


def test_readable_schemas_match_the_grants():
    granted = re.search(r"GRANT USAGE ON SCHEMA ([a-z, ]+) TO analytics_reader", SCHEMAS_SQL).group(1)
    assert {s.strip() for s in granted.split(",")} == batch.READABLE_SCHEMAS


@pytest.mark.parametrize(("schema", "table"), batch.TABLES)
def test_every_table_exists_in_a_migration(schema, table):
    assert f"CREATE TABLE {schema}.{table} " in MIGRATIONS or f"CREATE TABLE {schema}.{table}\n" in MIGRATIONS


def test_reads_with_the_read_only_role_and_the_env_password():
    options = batch.jdbc_options({"ANALYTICS_DB_PASSWORD": "from-env", "POSTGRES_DB": "market"})
    assert options["user"] == "analytics_reader"
    assert options["password"] == "from-env"
    assert options["url"] == "jdbc:postgresql://postgres:5432/market"


def test_refuses_to_run_without_a_password():
    with pytest.raises(SystemExit):
        batch.jdbc_options({})


def test_lands_in_the_raw_zone_one_folder_per_table():
    assert batch.raw_path("orders", "orders") == "s3a://raw/postgres/orders/orders"
    assert len({batch.raw_path(s, t) for s, t in batch.TABLES}) == len(batch.TABLES)
    assert batch.RUNS_PATH.startswith("s3a://raw/")


def test_summary_line_is_what_the_smoke_test_reads():
    assert batch.summary_line("orders", "orders", 60, 1.234) == "extracted orders.orders: 60 rows in 1.2s"


@pytest.mark.parametrize("job", sorted(JOBS.glob("*.py")), ids=lambda p: p.name)
def test_jobs_run_on_the_python_of_the_spark_image(job):
    # apache/spark:3.5.3 embarque Python 3.10 : pas de datetime.UTC (3.11), pas de `type X = ...` (3.12)
    source = job.read_text(encoding="utf-8")
    assert not re.search(r"from datetime import .*\bUTC\b|datetime\.UTC", source)
    assert not re.search(r"^type \w+ =", source, re.MULTILINE)


mongo = load("batch_mongo_to_raw")
MONGO_READER = (ROOT / "services/catalog-service/mongo/02_analytics_reader.js").read_text(encoding="utf-8")


def test_mongo_extract_uses_a_read_only_user():
    assert 'roles: [{ role: "read", db: "market" }]' in MONGO_READER
    assert "readWrite" not in MONGO_READER
    assert "process.env.ANALYTICS_DB_PASSWORD" in MONGO_READER  # aucun mot de passe dans le script
    assert "analytics_reader:" in mongo.mongo_uri({"ANALYTICS_DB_PASSWORD": "x"})


def test_mongo_extract_lands_in_the_raw_zone_and_skips_technical_collections():
    assert mongo.raw_path("catalog") == "s3a://raw/mongo/catalog"
    assert mongo.RUNS_PATH.startswith("s3a://raw/")
    assert "counters" not in mongo.COLLECTIONS


def test_spark_has_the_mongodb_connector():
    conf = (ROOT / "data/spark/spark-defaults.conf").read_text(encoding="utf-8")
    assert "org.mongodb.spark:mongo-spark-connector_2.12:" in conf


staging = load("raw_to_staging")


def test_timing_suffix_is_what_the_smoke_test_and_docs_read():
    assert staging.timing(2.0, 500) == " in 2.0s (250 rows/s)"
    # un jeu de données trop rapide pour être chronométré ne divise pas par zéro
    assert staging.timing(0.0, 5) == " in 0.0s (0 rows/s)"
