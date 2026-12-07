
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from app.core.database import get_db

from app.schemas import (
    IncidentSeverityUpdate,
)

from app.services.incident_service import (
    get_all_incidents,
    get_incident_by_id,
    get_incident_audits,
    acknowledge_incident,
    resolve_incident,
    reopen_incident,
    update_incident_severity,
    get_incident_statistics
)


router = APIRouter(
    prefix="/incidents",
    tags=["Incident Management"]
)


def incident_response(incident):

    return {
        "id": incident.id,
        "type": incident.incident_type,
        "severity": incident.severity,
        "message": incident.message,
        "status": incident.status,
        "created_at": incident.created_at.isoformat(),
        "acknowledged_at": (
            incident.acknowledged_at.isoformat()
            if incident.acknowledged_at else None
        ),
        "resolved_at": (
            incident.resolved_at.isoformat()
            if incident.resolved_at else None
        ),
        "updated_at": (
            incident.updated_at.isoformat()
            if incident.updated_at else None
        )
    }


def audit_response(audit):

    return {
        "id": audit.id,
        "incident_id": audit.incident_id,
        "action": audit.action,
        "old_value": audit.old_value,
        "new_value": audit.new_value,
        "actor": audit.actor,
        "details": audit.details,
        "created_at": audit.created_at.isoformat()
    }


@router.get("/statistics")
def incident_statistics(
    db: Session = Depends(get_db)
):

    return {
        "success": True,
        "statistics": get_incident_statistics(db)
    }


@router.get("/")
def incident_history(
    status: str | None = Query(default=None),
    severity: str | None = Query(default=None),
    incident_type: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db)
):

    if status and status not in ["OPEN", "ACKNOWLEDGED", "RESOLVED"]:
        raise HTTPException(400, "Invalid incident status")

    if severity and severity not in ["INFO", "WARNING", "CRITICAL"]:
        raise HTTPException(400, "Invalid incident severity")

    incidents, total = get_all_incidents(
        db,
        status,
        severity,
        incident_type,
        page,
        page_size
    )

    return {
        "success": True,
        "total_incidents": total,
        "page": page,
        "page_size": page_size,
        "total_pages": (total + page_size - 1) // page_size,
        "incidents": [
            incident_response(incident)
            for incident in incidents
        ]
    }


@router.get("/{incident_id}/audit")
def incident_audit_history(
    incident_id: int,
    db: Session = Depends(get_db)
):

    incident = get_incident_by_id(db, incident_id)

    if incident is None:
        raise HTTPException(404, "Incident not found")

    audits = get_incident_audits(db, incident_id)

    return {
        "success": True,
        "incident_id": incident_id,
        "total_events": len(audits),
        "history": [
            audit_response(audit)
            for audit in audits
        ]
    }


@router.get("/{incident_id}")
def incident_details(
    incident_id: int,
    db: Session = Depends(get_db)
):

    incident = get_incident_by_id(db, incident_id)

    if incident is None:
        raise HTTPException(404, "Incident not found")

    return {
        "success": True,
        "incident": incident_response(incident)
    }


@router.patch("/{incident_id}/acknowledge")
def acknowledge(
    incident_id: int,
    operator_request: Request,
    db: Session = Depends(get_db)
):

    try:
        incident = acknowledge_incident(
            db, incident_id, operator_request.state.operator
        )

        if incident is None:
            raise HTTPException(404, "Incident not found")

        return {
            "success": True,
            "message": "Incident acknowledged successfully",
            "incident": incident_response(incident)
        }

    except ValueError as error:
        raise HTTPException(409, str(error))


@router.patch("/{incident_id}/resolve")
def resolve(
    incident_id: int,
    operator_request: Request,
    db: Session = Depends(get_db)
):

    try:
        incident = resolve_incident(
            db, incident_id, operator_request.state.operator
        )

        if incident is None:
            raise HTTPException(404, "Incident not found")

        return {
            "success": True,
            "message": "Incident resolved successfully",
            "incident": incident_response(incident)
        }

    except ValueError as error:
        raise HTTPException(409, str(error))


@router.patch("/{incident_id}/reopen")
def reopen(
    incident_id: int,
    operator_request: Request,
    db: Session = Depends(get_db)
):

    try:
        incident = reopen_incident(
            db, incident_id, operator_request.state.operator
        )

        if incident is None:
            raise HTTPException(404, "Incident not found")

        return {
            "success": True,
            "message": "Incident reopened successfully",
            "incident": incident_response(incident)
        }

    except ValueError as error:
        raise HTTPException(409, str(error))


@router.patch("/{incident_id}/severity")
def change_severity(
    incident_id: int,
    operator_request: Request,
    request: IncidentSeverityUpdate,
    db: Session = Depends(get_db)
):

    try:
        incident = update_incident_severity(
            db,
            incident_id,
            request.severity,
            operator_request.state.operator
        )

        if incident is None:
            raise HTTPException(404, "Incident not found")

        return {
            "success": True,
            "message": "Incident severity updated successfully",
            "incident": incident_response(incident)
        }

    except ValueError as error:
        raise HTTPException(400, str(error))
