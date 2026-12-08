import asyncio
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy.exc import SQLAlchemyError

from app.core.config import MONITORING_INTERVAL_SECONDS
from app.services.monitoring_service import collect_and_save_metrics
from app.services.monitoring_service import MONITORING_UP
from app.core.database import SessionLocal
from app.core.config import MODEL_RETRAIN_INTERVAL_MINUTES
from app.services.prediction_service import TARGETS, train_and_evaluate

logger = logging.getLogger(__name__)

_last_model_retrain = datetime.min.replace(tzinfo=timezone.utc)


def run_monitoring_cycle() -> dict:
    db = SessionLocal()
    try:
        return collect_and_save_metrics(db)
    finally:
        db.close()


async def run_monitoring_loop() -> None:
    global _last_model_retrain
    while True:
        try:
            await asyncio.to_thread(run_monitoring_cycle)
            if (
                datetime.now(timezone.utc) - _last_model_retrain
                >= timedelta(minutes=MODEL_RETRAIN_INTERVAL_MINUTES)
            ):
                db = SessionLocal()
                try:
                    for target_name in TARGETS:
                        train_and_evaluate(db, target_name)
                finally:
                    db.close()
                _last_model_retrain = datetime.now(timezone.utc)
        except (SQLAlchemyError, OSError):
            MONITORING_UP.set(0)
            logger.exception("Scheduled monitoring cycle failed")
        await asyncio.sleep(MONITORING_INTERVAL_SECONDS)
