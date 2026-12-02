"""Local Spark (no Delta, no MinIO) to run the lake transforms on small hand-made rows.

Needs pyspark 3.5 and Java 17+. Without them the tests are skipped, except in CI (REQUIRE_SPARK=1).
"""

import importlib.util
import os
import sys
import time
from pathlib import Path

import pytest

JOBS = Path(__file__).resolve().parents[1] / "jobs"
sys.path.insert(0, str(JOBS))  # jobs import each other (streaming_alerts uses raw_to_staging)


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
    os.environ.setdefault("PYSPARK_PYTHON", sys.executable)  # workers on the same Python as the tests
    os.environ["TZ"] = "UTC"  # timestamps come back to Python in the local zone: make it UTC like the image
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
