from datetime import datetime, timedelta, timezone
import math
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.core.database import SessionLocal
from app.models import MetricSnapshot


def main() -> None:
    random.seed(42)
    db = SessionLocal()
    start = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=12)

    try:
        for index in range(2880):
            phase = index / 45
            incident_wave = 1 if index % 480 in range(430, 480) else 0
            cpu = 42 + 8 * math.sin(phase) + random.uniform(-4, 4)
            memory = 58 + 7 * math.sin(phase * 0.7) + random.uniform(-3, 3)
            disk = 48 + index * 0.012 + random.uniform(-0.5, 0.5)
            cpu += incident_wave * random.uniform(38, 48)
            memory += incident_wave * random.uniform(24, 34)
            disk += incident_wave * random.uniform(8, 14)

            db.add(
                MetricSnapshot(
                    timestamp=start + timedelta(seconds=15 * index),
                    cpu_usage_percent=max(0, min(100, cpu)),
                    memory_usage_percent=max(0, min(100, memory)),
                    disk_usage_percent=max(0, min(100, disk)),
                    ec2_cpu_usage_percent=None,
                    ec2_status_check_failed=None,
                )
            )
        db.commit()
    finally:
        db.close()

    print("Generated 2880 benchmark metric snapshots.")
    print("Run POST /monitoring/predictions/retrain to evaluate them.")


if __name__ == "__main__":
    main()
