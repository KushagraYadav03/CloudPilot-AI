
from datetime import datetime, timezone

from sqlalchemy import (
    Column,
    Integer,
    String,
    DateTime,
    Text,
    ForeignKey,
    Index,
)

from app.core.database import Base


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Incident(Base):
    __tablename__ = "incidents"

    id = Column(Integer, primary_key=True, index=True)

    incident_type = Column(String(100), nullable=False, index=True)

    severity = Column(String(50), nullable=False)

    message = Column(String(500), nullable=False)

    status = Column(
        String(50),
        default="OPEN",
        nullable=False,
        index=True
    )

    created_at = Column(
        DateTime,
        default=_utc_now,
        nullable=False
    )

    acknowledged_at = Column(DateTime, nullable=True)

    resolved_at = Column(DateTime, nullable=True)

    updated_at = Column(
        DateTime,
        default=_utc_now,
        onupdate=_utc_now,
        nullable=False
    )


class IncidentAudit(Base):
    __tablename__ = "incident_audits"

    id = Column(Integer, primary_key=True, index=True)

    incident_id = Column(
        Integer,
        ForeignKey("incidents.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    action = Column(String(100), nullable=False)

    old_value = Column(String(100), nullable=True)

    new_value = Column(String(100), nullable=True)

    actor = Column(String(100), nullable=False, default="system")

    details = Column(Text, nullable=True)

    created_at = Column(
        DateTime,
        default=_utc_now,
        nullable=False
    )

    __table_args__ = (
        Index(
            "ix_incident_audits_incident_created",
            "incident_id",
            "created_at"
        ),
    )


class IncidentInvestigation(Base):
    __tablename__ = "incident_investigations"

    id = Column(Integer, primary_key=True, index=True)
    incident_id = Column(
        Integer,
        ForeignKey("incidents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    provider = Column(String(50), nullable=False)
    summary = Column(Text, nullable=False)
    root_cause = Column(Text, nullable=False)
    confidence = Column(Integer, nullable=False)
    evidence_json = Column(Text, nullable=False)
    metrics_json = Column(Text, nullable=False)
    logs_json = Column(Text, nullable=False)
    source_status_json = Column(Text, nullable=False)
    created_at = Column(DateTime, default=_utc_now, nullable=False)


class RemediationRecommendation(Base):
    __tablename__ = "remediation_recommendations"

    id = Column(Integer, primary_key=True, index=True)
    investigation_id = Column(
        Integer,
        ForeignKey("incident_investigations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title = Column(String(200), nullable=False)
    description = Column(Text, nullable=False)
    risk_level = Column(String(20), nullable=False)
    approval_status = Column(String(20), default="PENDING", nullable=False)
    approved_by = Column(String(100), nullable=True)
    approved_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=_utc_now, nullable=False)


class RemediationExecution(Base):
    __tablename__ = "remediation_executions"

    id = Column(Integer, primary_key=True, index=True)
    recommendation_id = Column(
        Integer,
        ForeignKey("remediation_recommendations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    action_type = Column(String(100), nullable=False)
    status = Column(String(20), nullable=False, default="SUBMITTING")
    requested_by = Column(String(100), nullable=False)
    command_id = Column(String(100), nullable=True)
    result_summary = Column(Text, nullable=True)
    created_at = Column(DateTime, default=_utc_now, nullable=False)
    updated_at = Column(
        DateTime,
        default=_utc_now,
        onupdate=_utc_now,
        nullable=False,
    )
