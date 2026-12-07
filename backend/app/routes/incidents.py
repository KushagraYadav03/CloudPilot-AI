
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.services.incident_service import get_all_incidents

router = APIRouter(
    prefix="/incidents",
    tags=["Incident Management"]
)


@router.get("/")
def incident_history(db: Session = Depends(get_db)):

    incidents = get_all_incidents(db)

    return {
        "success": True,
        "total_incidents": len(incidents),
        "incidents": [
            {
                "id": incident.id,
                "type": incident.incident_type,
                "severity": incident.severity,
                "message": incident.message,
                "status": incident.status,
                "created_at": incident.created_at.isoformat()
            }
            for incident in incidents
        ]
    }
