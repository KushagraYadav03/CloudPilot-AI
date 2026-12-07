
from sqlalchemy.orm import Session

from app.models import Incident


def save_incidents(db: Session, incidents: list):

    saved_incidents = []

    for item in incidents:

        # Avoid duplicate open incidents
        existing = db.query(Incident).filter(
            Incident.incident_type == item["type"],
            Incident.status == "OPEN"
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
        db.commit()
        db.refresh(new_incident)

        saved_incidents.append(new_incident)

    return saved_incidents


def get_all_incidents(db: Session):

    return db.query(Incident).order_by(
        Incident.created_at.desc()
    ).all()
