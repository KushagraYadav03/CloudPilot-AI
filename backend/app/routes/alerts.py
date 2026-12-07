import logging
import re
from typing import Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.core.config import SLACK_WEBHOOK_URL
from app.core.database import get_db
from app.services.incident_service import (
    get_all_incidents,
    resolve_incident,
    save_incidents,
)

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Alertmanager"])


class AlertmanagerAlert(BaseModel):
    model_config = ConfigDict(extra="ignore")

    status: Literal["firing", "resolved"]
    labels: dict[str, str] = Field(default_factory=dict)
    annotations: dict[str, str] = Field(default_factory=dict)


class AlertmanagerNotification(BaseModel):
    model_config = ConfigDict(extra="ignore")

    status: Literal["firing", "resolved"]
    alerts: list[AlertmanagerAlert] = Field(default_factory=list, max_length=100)


def _incident_type(alert: AlertmanagerAlert) -> str:
    name = alert.labels.get("alertname", "unnamed")
    normalized = re.sub(r"[^A-Za-z0-9_]+", "_", name).strip("_").upper()
    return f"PROMETHEUS_{normalized or 'UNNAMED'}"[:100]


def _incident_severity(alert: AlertmanagerAlert) -> str:
    severity = alert.labels.get("severity", "").lower()
    if severity == "critical":
        return "CRITICAL"
    if severity in {"warning", "error"}:
        return "WARNING"
    return "INFO"


def _send_slack_notification(
    payload: AlertmanagerNotification,
) -> str:
    if not SLACK_WEBHOOK_URL:
        return "not_configured"

    lines = ["CloudPilot AI alert update:"]
    for alert in payload.alerts[:10]:
        name = alert.labels.get("alertname", "Unnamed alert")[:120]
        summary = alert.annotations.get(
            "summary",
            alert.annotations.get("description", "No summary provided."),
        )[:300]
        lines.append(
            f"- [{alert.status.upper()}] {name}: {summary}"
        )
    try:
        response = httpx.post(
            SLACK_WEBHOOK_URL,
            json={"text": "\n".join(lines)},
            timeout=5.0,
        )
        response.raise_for_status()
    except httpx.HTTPError as error:
        logger.error(
            "Slack alert delivery failed (%s)",
            type(error).__name__,
        )
        raise HTTPException(
            status_code=502,
            detail="Slack alert delivery failed.",
        ) from error
    return "sent"


@router.post("/alerts/alertmanager")
def receive_alertmanager_notification(
    payload: AlertmanagerNotification,
    db: Session = Depends(get_db),
):
    active_alerts = []
    resolved_count = 0
    for alert in payload.alerts:
        incident_type = _incident_type(alert)
        if alert.status == "resolved":
            incidents, _ = get_all_incidents(
                db,
                status="OPEN",
                incident_type=incident_type,
                page=1,
                page_size=100,
            )
            acknowledged, _ = get_all_incidents(
                db,
                status="ACKNOWLEDGED",
                incident_type=incident_type,
                page=1,
                page_size=100,
            )
            for incident in incidents + acknowledged:
                resolve_incident(
                    db,
                    incident.id,
                    actor="alertmanager",
                )
                resolved_count += 1
            continue

        summary = alert.annotations.get(
            "summary",
            alert.annotations.get("description", "Prometheus alert fired."),
        )
        active_alerts.append(
            {
                "type": incident_type,
                "severity": _incident_severity(alert),
                "message": summary[:500],
            }
        )

    created_or_active_count = 0
    if active_alerts:
        created_or_active_count = len(save_incidents(db, active_alerts))
    slack_status = _send_slack_notification(payload)
    return {
        "success": True,
        "active_incidents": created_or_active_count,
        "resolved_incidents": resolved_count,
        "slack_notification": slack_status,
    }
