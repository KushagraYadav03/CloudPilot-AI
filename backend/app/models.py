
from datetime import datetime, timezone

from sqlalchemy import (
    Column,
    Integer,
    String,
    DateTime,
    Text,
    ForeignKey,
    Float,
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


class MetricSnapshot(Base):
    __tablename__ = "metric_snapshots"

    id = Column(Integer, primary_key=True, index=True)
    timestamp = Column(DateTime, nullable=False, index=True)
    cpu_usage_percent = Column(Float, nullable=False)
    memory_usage_percent = Column(Float, nullable=False)
    disk_usage_percent = Column(Float, nullable=False)
    ec2_cpu_usage_percent = Column(Float, nullable=True)
    ec2_status_check_failed = Column(Integer, nullable=True)


class PredictionOutcome(Base):
    __tablename__ = "prediction_outcomes"

    id = Column(Integer, primary_key=True, index=True)
    snapshot_id = Column(
        Integer,
        ForeignKey("metric_snapshots.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    target = Column(String(100), nullable=False, index=True)
    model_name = Column(String(100), nullable=False)
    model_version = Column(String(100), nullable=False)
    predicted_probability = Column(Float, nullable=False)
    predicted_at = Column(DateTime, nullable=False, index=True)
    horizon_at = Column(DateTime, nullable=False)
    challenger_probability = Column(Float, nullable=True)
    challenger_model_name = Column(String(100), nullable=True)
    outcome_label = Column(Integer, nullable=True)
    outcome_recorded_at = Column(DateTime, nullable=True)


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
