
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.services.monitoring_service import collect_and_save_metrics

router = APIRouter(
    prefix="/monitoring",
    tags=["Infrastructure Monitoring"]
)


@router.get("/metrics")
def system_metrics(db: Session = Depends(get_db)):
    return collect_and_save_metrics(db)
