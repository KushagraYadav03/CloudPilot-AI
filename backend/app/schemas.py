
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict


SeverityLevel = Literal["INFO", "WARNING", "CRITICAL"]


class IncidentSeverityUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    severity: SeverityLevel


class IncidentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    incident_type: str
    severity: str
    message: str
    status: str
    created_at: datetime
    acknowledged_at: datetime | None
    resolved_at: datetime | None
    updated_at: datetime | None


class IncidentAuditResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    incident_id: int
    action: str
    old_value: str | None
    new_value: str | None
    actor: str
    details: str | None
    created_at: datetime


class RemediationExecutionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["restart_cloudpilot_backend"]


class InvestigationConsentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirm_external_processing: Literal[True]
