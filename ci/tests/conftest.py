from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SERVICES = sorted([*(ROOT / "services").glob("*-service"), ROOT / "data" / "dashboard-api"])
