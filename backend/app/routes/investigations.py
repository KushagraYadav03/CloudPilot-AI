from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models import (
    Incident,
    RemediationExecution,
    RemediationRecommendation,
)
from app.schemas import (
    InvestigationConsentRequest,
    RemediationExecutionRequest,
)
from app.services.investigation_service import (
    InvestigationConfigurationError,
    InvestigationProviderError,
    approve_recommendation,
    get_investigations,
    run_investigation,
)
from app.services.remediation_service import (
    RemediationConfigurationError,
    RemediationProviderError,
    execute_approved_restart,
    refresh_execution_status,
)

router = APIRouter(tags=["AI Investigation"])


@router.post("/incidents/{incident_id}/investigate")
def investigate_incident(
    incident_id: int,
    request: InvestigationConsentRequest,
    db: Session = Depends(get_db),
):
    if not request.confirm_external_processing:
        raise HTTPException(
            status_code=400,
            detail="External processing consent is required.",
        )

    incident = db.query(Incident).filter(Incident.id == incident_id).first()
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")

    try:
        return {
            "success": True,
            "investigation": run_investigation(db, incident),
        }
    except InvestigationConfigurationError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except InvestigationProviderError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error


@router.get("/incidents/{incident_id}/investigations")
def incident_investigations(
    incident_id: int,
    db: Session = Depends(get_db),
):
    incident = db.query(Incident.id).filter(Incident.id == incident_id).first()
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")

    return {
        "success": True,
        "investigations": get_investigations(db, incident_id),
    }


@router.post("/remediations/{recommendation_id}/approve")
def approve_remediation(
    recommendation_id: int,
    operator_request: Request,
    db: Session = Depends(get_db),
):
    recommendation = (
        db.query(RemediationRecommendation)
        .filter(RemediationRecommendation.id == recommendation_id)
        .with_for_update()
        .first()
    )
    if recommendation is None:
        raise HTTPException(
            status_code=404,
            detail="Remediation recommendation not found",
        )

    try:
        approve_recommendation(
            db,
            recommendation,
            operator_request.state.operator,
        )
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error

    return {
        "success": True,
        "message": "Recommendation approved. No action was executed.",
        "recommendation": {
            "id": recommendation.id,
            "approval_status": recommendation.approval_status,
            "approved_by": recommendation.approved_by,
            "approved_at": recommendation.approved_at.isoformat(),
        },
    }


def execution_response(execution: RemediationExecution) -> dict:
    return {
        "id": execution.id,
        "recommendation_id": execution.recommendation_id,
        "action": execution.action_type,
        "status": execution.status,
        "requested_by": execution.requested_by,
        "command_id": execution.command_id,
        "result_summary": execution.result_summary,
        "created_at": execution.created_at.isoformat(),
        "updated_at": execution.updated_at.isoformat(),
    }


@router.post("/remediations/{recommendation_id}/execute")
def execute_remediation(
    recommendation_id: int,
    operator_request: Request,
    request: RemediationExecutionRequest,
    db: Session = Depends(get_db),
):
    try:
        execution = execute_approved_restart(
            db,
            recommendation_id,
            operator_request.state.operator,
            request.action,
        )
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except RemediationConfigurationError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except RemediationProviderError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error

    return {
        "success": True,
        "message": "The fixed backend restart was submitted to AWS Systems Manager.",
        "execution": execution_response(execution),
    }


@router.get("/remediations/{recommendation_id}/execution")
def remediation_execution_status(
    recommendation_id: int,
    operator_request: Request,
    db: Session = Depends(get_db),
):
    execution = (
        db.query(RemediationExecution)
        .filter(RemediationExecution.recommendation_id == recommendation_id)
        .order_by(RemediationExecution.id.desc())
        .first()
    )
    if execution is None:
        raise HTTPException(status_code=404, detail="No execution was submitted.")

    try:
        execution = refresh_execution_status(
            db,
            execution,
            operator_request.state.operator,
        )
    except RemediationConfigurationError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except RemediationProviderError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error

    return {
        "success": True,
        "execution": execution_response(execution),
    }
