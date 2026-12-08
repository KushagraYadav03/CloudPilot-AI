
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.services.monitoring_service import collect_and_save_metrics
from app.services.prediction_service import (
    TARGETS,
    benchmark_models,
    get_predictions,
    load_evaluation,
    resolve_prediction_outcomes,
    train_and_evaluate,
)

router = APIRouter(
    prefix="/monitoring",
    tags=["Infrastructure Monitoring"]
)


@router.get("/metrics")
def system_metrics(db: Session = Depends(get_db)):
    return collect_and_save_metrics(db)


@router.get("/predictions")
def incident_predictions(db: Session = Depends(get_db)):
    return get_predictions(db)


@router.post("/predictions/retrain")
def retrain_predictions(db: Session = Depends(get_db)):
    return {
        "evaluations": [
            train_and_evaluate(db, target_name)
            for target_name in TARGETS
        ]
    }


@router.get("/predictions/evaluation")
def prediction_evaluation(db: Session = Depends(get_db)):
    return {
        target_name: load_evaluation(target_name)
        for target_name in TARGETS
    }


@router.get("/predictions/benchmark")
def prediction_benchmark(db: Session = Depends(get_db)):
    return {
        target_name: benchmark_models(db, target_name)
        for target_name in TARGETS
    }


@router.post("/predictions/outcomes/resolve")
def resolve_prediction_labels(db: Session = Depends(get_db)):
    return resolve_prediction_outcomes(db)
