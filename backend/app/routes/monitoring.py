
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.services.monitor import get_system_metrics
from app.services.incident_detector import detect_incidents
from app.services.incident_service import save_incidents
from app.core.database import get_db

router = APIRouter(
    prefix="/monitoring",
    tags=["Infrastructure Monitoring"]
)


@router.get("/metrics")
def system_metrics(db: Session = Depends(get_db)):

    metrics = get_system_metrics()

    incidents = detect_incidents(metrics)

    saved_incidents = save_incidents(db, incidents)

    return {
        "success": True,
        "data": metrics,
        "incidents": incidents,
        "incident_count": len(incidents),
        "saved_incident_count": len(saved_incidents)
    }
