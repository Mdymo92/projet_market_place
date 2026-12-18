"""Spark local (sans Delta, sans MinIO) pour lancer les transformations du lake sur de petites lignes faites à la main.

Nécessite pyspark 3.5 et Java 17+. Sans eux les tests sont ignorés, sauf en CI (REQUIRE_SPARK=1).
"""

import importlib.util
import os
import sys
import time
from pathlib import Path

import pytest

JOBS = Path(__file__).resolve().parents[1] / "jobs"
sys.path.insert(0, str(JOBS))  # les jobs s'importent entre eux (streaming_alerts utilise raw_to_staging)


def load_job(name: str):
    spec = importlib.util.spec_from_file_location(name, JOBS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="session")
def spark():
    try:
        from pyspark.sql import SparkSession
    except ImportError:
        if os.getenv("REQUIRE_SPARK"):
            raise
        pytest.skip("pyspark not installed (pip install -r data/spark/requirements-test.txt)")
    os.environ.setdefault("PYSPARK_PYTHON", sys.executable)  # les workers sur le même Python que les tests
    # les timestamps reviennent en Python dans le fuseau local : le mettre en UTC comme l'image
    os.environ["TZ"] = "UTC"
    time.tzset()
    session = (
        SparkSession.builder.master("local[1]")
        .appName("lake-tests")
        .config("spark.sql.shuffle.partitions", "1")
        .config("spark.ui.enabled", "false")
        .config("spark.sql.session.timeZone", "UTC")
        .getOrCreate()
    )
    session.sparkContext.setLogLevel("ERROR")
    yield session
    session.stop()
