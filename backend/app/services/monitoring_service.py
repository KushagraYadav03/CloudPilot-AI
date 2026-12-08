from datetime import datetime

from sqlalchemy.orm import Session

from app.services.incident_detector import detect_incidents
from app.services.incident_service import save_incidents
from app.services.cloudwatch_service import collect_ec2_metrics
from app.services.monitor import publish_ec2_metrics, get_system_metrics
from app.services.prediction_service import (
    get_predictions,
    save_metric_snapshot,
)
from prometheus_client import Gauge

MONITORING_UP = Gauge(
    "cloudpilot_monitoring_up",
    "Whether the latest monitoring collection succeeded",
)
LAST_MONITORING_TIMESTAMP = Gauge(
    "cloudpilot_last_monitoring_timestamp",
    "Unix timestamp of the most recent monitoring collection",
)

def collect_and_save_metrics(db: Session) -> dict:
    metrics = get_system_metrics()
    aws_metrics = collect_ec2_metrics()
    metrics.update(aws_metrics)
    publish_ec2_metrics(aws_metrics)
    incidents = detect_incidents(metrics)
    saved_incidents = save_incidents(db, incidents)
    save_metric_snapshot(db, metrics)
    predictions = get_predictions(db)
    MONITORING_UP.set(1)
    LAST_MONITORING_TIMESTAMP.set(
        datetime.fromisoformat(metrics["timestamp"]).timestamp()
    )

    return {
        "success": True,
        "data": metrics,
        "incidents": incidents,
        "incident_count": len(incidents),
        "saved_incident_count": len(saved_incidents),
        "predictions": predictions,
    }
