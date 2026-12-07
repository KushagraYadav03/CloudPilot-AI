
from datetime import datetime, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session
from prometheus_client import Counter

from app.models import Incident, IncidentAudit


VALID_STATUSES = ["OPEN", "ACKNOWLEDGED", "RESOLVED"]
VALID_SEVERITIES = ["INFO", "WARNING", "CRITICAL"]
INCIDENTS_CREATED = Counter(
    "cloudpilot_incidents_detected_total",
    "Total incidents created by automatic monitoring",
    ["incident_type", "severity"],
)


def create_audit(
    db: Session,
    incident_id: int,
    action: str,
    actor: str,
    old_value: str = None,
    new_value: str = None,
    details: str = None
):
    audit = IncidentAudit(
        incident_id=incident_id,
        action=action,
        old_value=old_value,
        new_value=new_value,
        actor=actor,
        details=details
    )

    db.add(audit)
    return audit


def save_incidents(db: Session, incidents: list):

    saved_incidents = []
    newly_created = []

    try:
        for item in incidents:

            existing = db.query(Incident).filter(
                Incident.incident_type == item["type"],
                Incident.status.in_(["OPEN", "ACKNOWLEDGED"])
            ).first()

            if existing:
                saved_incidents.append(existing)
                continue

            new_incident = Incident(
                incident_type=item["type"],
                severity=item["severity"],
                message=item["message"],
                status="OPEN"
            )

            db.add(new_incident)
            db.flush()
            newly_created.append(new_incident)

            create_audit(
                db,
                new_incident.id,
                "INCIDENT_CREATED",
                "monitoring_system",
                new_value="OPEN",
                details="Incident automatically detected by monitoring"
            )

            saved_incidents.append(new_incident)

        db.commit()

        for incident in newly_created:
            INCIDENTS_CREATED.labels(
                incident_type=incident.incident_type,
                severity=incident.severity,
            ).inc()

        for incident in saved_incidents:
            db.refresh(incident)

        return saved_incidents

    except Exception:
        db.rollback()
        raise


def get_all_incidents(
    db: Session,
    status: str = None,
    severity: str = None,
    incident_type: str = None,
    page: int = 1,
    page_size: int = 20
):

    query = db.query(Incident)

    if status:
        query = query.filter(Incident.status == status)

    if severity:
        query = query.filter(Incident.severity == severity)

    if incident_type:
        query = query.filter(
            Incident.incident_type == incident_type
        )

    total = query.count()

    incidents = query.order_by(
        Incident.created_at.desc(),
        Incident.id.desc()
    ).offset(
        (page - 1) * page_size
    ).limit(page_size).all()

    return incidents, total


def get_incident_by_id(db: Session, incident_id: int):

    return db.query(Incident).filter(
        Incident.id == incident_id
    ).first()


def get_incident_audits(db: Session, incident_id: int):

    return db.query(IncidentAudit).filter(
        IncidentAudit.incident_id == incident_id
    ).order_by(
        IncidentAudit.created_at.desc(),
        IncidentAudit.id.desc()
    ).all()


def update_incident_status(
    db: Session,
    incident_id: int,
    allowed_statuses: list,
    new_status: str,
    actor: str = "operator"
):

    try:
        incident = db.query(Incident).filter(
            Incident.id == incident_id
        ).with_for_update().first()

        if incident is None:
            return None

        if incident.status not in allowed_statuses:
            raise ValueError(
                f"Cannot change status from "
                f"{incident.status} to {new_status}"
            )

        old_status = incident.status
        now = datetime.now(timezone.utc).replace(tzinfo=None)

        incident.status = new_status
        incident.updated_at = now

        if new_status == "ACKNOWLEDGED":
            incident.acknowledged_at = now

        elif new_status == "RESOLVED":
            incident.resolved_at = now

        elif new_status == "OPEN":
            incident.acknowledged_at = None
            incident.resolved_at = None

        create_audit(
            db,
            incident.id,
            f"STATUS_CHANGED",
            actor,
            old_value=old_status,
            new_value=new_status
        )

        db.commit()
        db.refresh(incident)

        return incident

    except ValueError:
        db.rollback()
        raise

    except Exception:
        db.rollback()
        raise


def acknowledge_incident(
    db: Session,
    incident_id: int,
    actor: str = "operator"
):
    return update_incident_status(
        db,
        incident_id,
        ["OPEN"],
        "ACKNOWLEDGED",
        actor
    )


def resolve_incident(
    db: Session,
    incident_id: int,
    actor: str = "operator"
):
    return update_incident_status(
        db,
        incident_id,
        ["OPEN", "ACKNOWLEDGED"],
        "RESOLVED",
        actor
    )


def reopen_incident(
    db: Session,
    incident_id: int,
    actor: str = "operator"
):
    return update_incident_status(
        db,
        incident_id,
        ["RESOLVED"],
        "OPEN",
        actor
    )


def update_incident_severity(
    db: Session,
    incident_id: int,
    severity: str,
    actor: str = "operator"
):

    if severity not in VALID_SEVERITIES:
        raise ValueError("Invalid incident severity")

    try:
        incident = db.query(Incident).filter(
            Incident.id == incident_id
        ).with_for_update().first()

        if incident is None:
            return None

        old_severity = incident.severity

        if old_severity == severity:
            return incident

        incident.severity = severity
        incident.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)

        create_audit(
            db,
            incident.id,
            "SEVERITY_CHANGED",
            actor,
            old_value=old_severity,
            new_value=severity
        )

        db.commit()
        db.refresh(incident)

        return incident

    except Exception:
        db.rollback()
        raise


def get_incident_statistics(db: Session):

    total = db.query(func.count(Incident.id)).scalar()

    status_counts = dict(
        db.query(
            Incident.status,
            func.count(Incident.id)
        ).group_by(Incident.status).all()
    )

    severity_counts = dict(
        db.query(
            Incident.severity,
            func.count(Incident.id)
        ).group_by(Incident.severity).all()
    )

    return {
        "total_incidents": total,
        "status": {
            status: status_counts.get(status, 0)
            for status in VALID_STATUSES
        },
        "severity": {
            severity: severity_counts.get(severity, 0)
            for severity in VALID_SEVERITIES
        }
    }
