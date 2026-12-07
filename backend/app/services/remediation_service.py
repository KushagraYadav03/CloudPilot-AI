import logging
import re
from datetime import datetime, timezone

import boto3
from botocore.exceptions import BotoCoreError, ClientError
from sqlalchemy.orm import Session

from app.core.config import (
    AWS_EC2_INSTANCE_ID,
    AWS_REGION,
    CLOUDPILOT_API_HOST_PORT,
    CLOUDPILOT_DEPLOY_PATH,
)
from app.models import (
    IncidentInvestigation,
    RemediationExecution,
    RemediationRecommendation,
)
from app.services.incident_service import create_audit

logger = logging.getLogger(__name__)

RESTART_BACKEND_COMMAND = (
    "docker compose -f docker-compose.yml "
    "-f docker-compose.observability.yml restart backend"
)
ALLOWED_ACTIONS = {"restart_cloudpilot_backend"}
INSTANCE_ID_PATTERN = re.compile(r"i-[0-9a-f]{8,17}")
DEPLOY_PATH_PATTERN = re.compile(r"/[A-Za-z0-9_./-]{1,200}")


class RemediationConfigurationError(Exception):
    pass


class RemediationProviderError(Exception):
    pass


def _validate_target() -> None:
    if not AWS_REGION or not AWS_EC2_INSTANCE_ID:
        raise RemediationConfigurationError(
            "AWS_REGION and AWS_EC2_INSTANCE_ID must be configured."
        )
    if not INSTANCE_ID_PATTERN.fullmatch(AWS_EC2_INSTANCE_ID):
        raise RemediationConfigurationError(
            "AWS_EC2_INSTANCE_ID is not a valid EC2 instance identifier."
        )
    if (
        not DEPLOY_PATH_PATTERN.fullmatch(CLOUDPILOT_DEPLOY_PATH)
        or ".." in CLOUDPILOT_DEPLOY_PATH.split("/")
    ):
        raise RemediationConfigurationError(
            "CLOUDPILOT_DEPLOY_PATH must be a safe absolute path."
        )
    if (
        not CLOUDPILOT_API_HOST_PORT.isdecimal()
        or not 1 <= int(CLOUDPILOT_API_HOST_PORT) <= 65535
    ):
        raise RemediationConfigurationError(
            "CLOUDPILOT_API_HOST_PORT must be a valid TCP port."
        )


def _submit_restart() -> str:
    _validate_target()
    health_check_command = (
        "curl --fail --silent --show-error --retry 8 --retry-delay 2 "
        "--connect-timeout 2 --max-time 5 "
        f"http://127.0.0.1:{CLOUDPILOT_API_HOST_PORT}/health"
    )
    restart_and_check_command = (
        f"{RESTART_BACKEND_COMMAND} && {health_check_command}"
    )
    try:
        response = boto3.client(
            "ssm",
            region_name=AWS_REGION,
        ).send_command(
            InstanceIds=[AWS_EC2_INSTANCE_ID],
            DocumentName="AWS-RunShellScript",
            Parameters={
                "commands": [restart_and_check_command],
                "workingDirectory": [CLOUDPILOT_DEPLOY_PATH],
                "executionTimeout": ["120"],
            },
            Comment="CloudPilot human-approved backend restart",
            TimeoutSeconds=120,
            MaxConcurrency="1",
            MaxErrors="0",
        )
    except (BotoCoreError, ClientError) as error:
        logger.error(
            "SSM remediation submission failed (%s)",
            type(error).__name__,
        )
        raise RemediationProviderError(
            "AWS Systems Manager could not submit the approved action. "
            "Check the EC2 SSM registration and IAM permissions."
        ) from error

    command_id = response.get("Command", {}).get("CommandId")
    if not command_id:
        raise RemediationProviderError(
            "AWS Systems Manager returned no command identifier."
        )
    return command_id


def execute_approved_restart(
    db: Session,
    recommendation_id: int,
    actor: str,
    action: str,
) -> RemediationExecution:
    if action not in ALLOWED_ACTIONS:
        raise ValueError("This remediation action is not allowlisted.")

    recommendation = (
        db.query(RemediationRecommendation)
        .filter(RemediationRecommendation.id == recommendation_id)
        .with_for_update()
        .first()
    )
    if recommendation is None:
        raise LookupError("Remediation recommendation not found.")
    if recommendation.approval_status != "APPROVED":
        raise ValueError("The recommendation must be approved first.")

    active_execution = (
        db.query(RemediationExecution)
        .filter(
            RemediationExecution.recommendation_id == recommendation_id,
            RemediationExecution.status.in_(
                ["SUBMITTING", "SUBMITTED", "IN_PROGRESS", "SUCCEEDED"]
            ),
        )
        .order_by(RemediationExecution.id.desc())
        .first()
    )
    if active_execution is not None:
        raise ValueError(
            "This recommendation already has an active or successful execution."
        )

    investigation = db.get(
        IncidentInvestigation,
        recommendation.investigation_id,
    )
    if investigation is None:
        raise ValueError("The related investigation no longer exists.")

    execution = RemediationExecution(
        recommendation_id=recommendation_id,
        action_type=action,
        status="SUBMITTING",
        requested_by=actor,
    )
    db.add(execution)
    db.flush()
    create_audit(
        db,
        investigation.incident_id,
        "REMEDIATION_EXECUTION_REQUESTED",
        actor,
        new_value=action,
        details="Submitted fixed CloudPilot backend restart through AWS SSM.",
    )
    db.commit()
    db.refresh(execution)

    try:
        execution.command_id = _submit_restart()
        execution.status = "SUBMITTED"
        execution.result_summary = "Command accepted by AWS Systems Manager."
    except (RemediationConfigurationError, RemediationProviderError) as error:
        execution.status = "FAILED"
        execution.result_summary = str(error)
        execution.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
        create_audit(
            db,
            investigation.incident_id,
            "REMEDIATION_EXECUTION_FAILED",
            actor,
            old_value="SUBMITTING",
            new_value="FAILED",
            details=str(error),
        )
        db.commit()
        raise

    execution.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
    db.commit()
    db.refresh(execution)
    return execution


def refresh_execution_status(
    db: Session,
    execution: RemediationExecution,
    actor: str,
) -> RemediationExecution:
    if execution.status not in {"SUBMITTED", "IN_PROGRESS"}:
        return execution
    _validate_target()
    try:
        response = boto3.client(
            "ssm",
            region_name=AWS_REGION,
        ).get_command_invocation(
            CommandId=execution.command_id,
            InstanceId=AWS_EC2_INSTANCE_ID,
        )
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") == "InvocationDoesNotExist":
            return execution
        logger.warning(
            "SSM remediation status lookup failed (%s)",
            type(error).__name__,
        )
        raise RemediationProviderError(
            "AWS Systems Manager could not retrieve the command status."
        ) from error
    except BotoCoreError as error:
        logger.warning(
            "SSM remediation status lookup failed (%s)",
            type(error).__name__,
        )
        raise RemediationProviderError(
            "AWS Systems Manager could not retrieve the command status."
        ) from error

    ssm_status = response.get("Status", "")
    status_map = {
        "Pending": "SUBMITTED",
        "InProgress": "IN_PROGRESS",
        "Delayed": "SUBMITTED",
        "Success": "SUCCEEDED",
        "Cancelled": "FAILED",
        "TimedOut": "FAILED",
        "Failed": "FAILED",
        "Cancelling": "IN_PROGRESS",
        "DeliveryTimedOut": "FAILED",
        "ExecutionTimedOut": "FAILED",
        "Undeliverable": "FAILED",
        "Terminated": "FAILED",
        "InvalidPlatform": "FAILED",
    }
    new_status = status_map.get(ssm_status)
    if new_status is None:
        logger.warning("SSM returned an unknown command status: %s", ssm_status)
        raise RemediationProviderError(
            "AWS Systems Manager returned an unknown command status."
        )

    if execution.status != new_status:
        old_status = execution.status
        execution.status = new_status
        execution.result_summary = (
            "Command completed successfully."
            if new_status == "SUCCEEDED"
            else "Command failed on the EC2 instance."
            if new_status == "FAILED"
            else "Command is being processed."
        )
        execution.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
        investigation = db.get(
            IncidentInvestigation,
            db.query(RemediationRecommendation)
            .filter(
                RemediationRecommendation.id == execution.recommendation_id
            )
            .one()
            .investigation_id,
        )
        if investigation is not None and new_status in {"SUCCEEDED", "FAILED"}:
            create_audit(
                db,
                investigation.incident_id,
                f"REMEDIATION_EXECUTION_{new_status}",
                actor,
                old_value=old_status,
                new_value=new_status,
                details=execution.result_summary,
            )
        db.commit()
        db.refresh(execution)
    return execution
