import asyncio
import logging

from sqlalchemy.exc import SQLAlchemyError

from app.core.config import MONITORING_INTERVAL_SECONDS
from app.core.database import SessionLocal
from app.services.monitoring_service import collect_and_save_metrics
from app.services.monitoring_service import MONITORING_UP

logger = logging.getLogger(__name__)


def run_monitoring_cycle() -> dict:
    db = SessionLocal()
    try:
        return collect_and_save_metrics(db)
    finally:
        db.close()


async def run_monitoring_loop() -> None:
    while True:
        try:
            await asyncio.to_thread(run_monitoring_cycle)
        except (SQLAlchemyError, OSError):
            MONITORING_UP.set(0)
            logger.exception("Scheduled monitoring cycle failed")
        await asyncio.sleep(MONITORING_INTERVAL_SECONDS)
