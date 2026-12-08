import os
import tempfile
import uuid
from pathlib import Path
from types import SimpleNamespace

import httpx

test_database_path = (
    Path(tempfile.gettempdir()) / f"cloudpilot-test-{uuid.uuid4().hex}.db"
)
os.environ["DATABASE_URL"] = f"sqlite:///{test_database_path.as_posix()}"
os.environ["MONITORING_ENABLED"] = "false"
os.environ["GEMINI_API_KEY"] = ""
os.environ["APP_ENV"] = "development"
os.environ["CLOUDPILOT_API_TOKEN"] = ""
os.environ["PREDICTION_MODEL_DIR"] = str(
    Path(tempfile.gettempdir()) / f"cloudpilot-models-{uuid.uuid4().hex}"
)

import pytest
from fastapi.testclient import TestClient

from app.core.database import Base, SessionLocal, engine
from app.main import app
from app.models import (
    Incident,
    IncidentInvestigation,
    PredictionOutcome,
    RemediationRecommendation,
)


@pytest.fixture
def client(monkeypatch):
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    monkeypatch.setattr(
        "app.services.monitoring_service.collect_ec2_metrics",
        lambda: {
            "aws_ec2_cpu_utilization_percent": None,
            "aws_ec2_status_check_failed": None,
            "aws_ec2_source_status": "not_configured",
        },
    )
    monkeypatch.setattr("app.routes.alerts.SLACK_WEBHOOK_URL", "")

    with TestClient(app) as test_client:
        yield test_client

    Base.metadata.drop_all(bind=engine)


def test_health_checks_database(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "healthy"


def test_monitoring_saves_threshold_incident_once(client, monkeypatch):
    metrics = {
        "timestamp": "2026-12-07T00:00:00+00:00",
        "cpu_usage_percent": 95,
        "memory_usage_percent": 40,
        "memory_total_gb": 16,
        "disk_usage_percent": 50,
        "status": "healthy",
    }
    monkeypatch.setattr(
        "app.services.monitoring_service.get_system_metrics",
        lambda: metrics,
    )

    first = client.get("/monitoring/metrics")
    second = client.get("/monitoring/metrics")

    assert first.status_code == 200
    assert first.json()["saved_incident_count"] == 1
    assert second.json()["saved_incident_count"] == 1
    history = client.get("/incidents/").json()
    assert history["total_incidents"] == 1


def test_monitoring_exposes_ml_prediction(client, monkeypatch):
    metrics = {
        "timestamp": "2026-12-07T00:00:00+00:00",
        "cpu_usage_percent": 75,
        "memory_usage_percent": 82,
        "memory_total_gb": 16,
        "disk_usage_percent": 55,
        "status": "healthy",
    }
    monkeypatch.setattr(
        "app.services.monitoring_service.get_system_metrics",
        lambda: metrics,
    )

    monitoring = client.get("/monitoring/metrics")
    prediction_response = client.get("/monitoring/predictions")

    assert monitoring.status_code == 200
    assert monitoring.json()["predictions"]["available"] is True
    assert prediction_response.status_code == 200
    predictions = prediction_response.json()
    assert predictions["horizon_minutes"] == 15
    assert predictions["model_status"] in {"fallback", "trained"}
    assert predictions["predictions"]
    assert {"probability", "risk_level", "explanation"} <= set(
        predictions["predictions"][0].keys()
    )
    assert "drift" in predictions
    assert "evaluations" in predictions
    assert "prediction_monitoring" in predictions
    db = SessionLocal()
    assert db.query(PredictionOutcome).count() == 4
    db.close()


def test_prediction_retraining_reports_insufficient_data(client):
    retrain = client.post("/monitoring/predictions/retrain")

    assert retrain.status_code == 200
    evaluations = retrain.json()["evaluations"]
    assert evaluations
    assert all(
        item["status"] in {
            "insufficient_data",
            "insufficient_class_diversity",
            "trained",
        }
        for item in evaluations
    )


def test_prediction_benchmark_endpoint_reports_model_comparison(client):
    benchmark = client.get("/monitoring/predictions/benchmark")

    assert benchmark.status_code == 200
    results = benchmark.json()
    assert results
    assert all(
        item["status"] in {
            "insufficient_data",
            "insufficient_class_diversity",
            "trained",
        }
        for item in results.values()
    )


def test_incident_acknowledgement_is_audited(client):
    db = SessionLocal()
    incident = Incident(
        incident_type="HIGH_CPU_USAGE",
        severity="WARNING",
        message="CPU usage is above threshold",
        status="OPEN",
    )
    db.add(incident)
    db.commit()
    incident_id = incident.id
    db.close()

    response = client.patch(
        f"/incidents/{incident_id}/acknowledge",
    )

    assert response.status_code == 200
    assert response.json()["incident"]["status"] == "ACKNOWLEDGED"
    audit = client.get(f"/incidents/{incident_id}/audit").json()
    assert audit["history"][0]["actor"] == "cloudpilot-operator"


def test_investigation_requires_gemini_configuration(client):
    without_consent = client.post("/incidents/1/investigate")
    assert without_consent.status_code == 422

    response = client.post(
        "/incidents/1/investigate",
        json={"confirm_external_processing": True},
    )

    assert response.status_code == 404

    db = SessionLocal()
    incident = Incident(
        incident_type="HIGH_CPU_USAGE",
        severity="WARNING",
        message="CPU usage is above threshold",
        status="OPEN",
    )
    db.add(incident)
    db.commit()
    incident_id = incident.id
    db.close()

    response = client.post(
        f"/incidents/{incident_id}/investigate",
        json={"confirm_external_processing": True},
    )

    assert response.status_code == 503
    assert "GEMINI_API_KEY" in response.json()["detail"]


def test_investigation_collects_context_and_saves_proposals(
    client,
    monkeypatch,
):
    import app.services.investigation_service as service

    metrics = {
        "timestamp": "2026-12-07T00:00:00+00:00",
        "cpu_usage_percent": 45,
        "memory_usage_percent": 55,
        "memory_total_gb": 16,
        "disk_usage_percent": 60,
        "status": "healthy",
    }
    monkeypatch.setattr(service, "get_system_metrics", lambda: metrics)
    monkeypatch.setattr(
        service,
        "collect_ec2_metrics",
        lambda: {
            "aws_ec2_cpu_utilization_percent": None,
            "aws_ec2_status_check_failed": None,
            "aws_ec2_source_status": "not_configured",
        },
    )
    monkeypatch.setattr(service, "GEMINI_API_KEY", "test-key")
    captured_prompt = {}

    class FakeModels:
        def generate_content(self, **kwargs):
            captured_prompt["contents"] = kwargs["contents"]
            captured_prompt["config"] = kwargs["config"]
            return SimpleNamespace(
                text=(
                    '{"summary":"CPU pressure detected",'
                    '"root_cause":"High process CPU usage",'
                    '"confidence":80,'
                    '"evidence":["Prometheus reports high CPU"],'
                    '"recommendations":[{"title":"Inspect top processes",'
                    '"description":"Review CPU-heavy processes before action.",'
                    '"risk_level":"LOW"}]}'
                ),
                parsed=None,
            )

    monkeypatch.setattr(
        service.genai,
        "Client",
        lambda **kwargs: (
            captured_prompt.update({"client_options": kwargs})
            or SimpleNamespace(models=FakeModels())
        ),
    )

    def fake_get(url, **kwargs):
        if url.endswith("/api/v1/query"):
            payload = {
                "data": {
                    "result": [
                        {
                            "metric": {"__name__": "cloudpilot_cpu_usage_percent"},
                            "value": [1, "91"],
                        }
                    ]
                }
            }
        else:
            payload = {
                "data": {
                    "result": [
                        {
                            "values": [
                                [1, "password=hidden Bearer private-token"]
                            ]
                        }
                    ]
                }
            }
        return httpx.Response(
            200,
            json=payload,
            request=httpx.Request("GET", url),
        )

    monkeypatch.setattr(service.httpx, "get", fake_get)

    db = SessionLocal()
    incident = Incident(
        incident_type="HIGH_CPU_USAGE",
        severity="WARNING",
        message="CPU usage is above threshold",
        status="OPEN",
    )
    db.add(incident)
    db.commit()
    incident_id = incident.id
    db.close()

    response = client.post(
        f"/incidents/{incident_id}/investigate",
        json={"confirm_external_processing": True},
    )

    assert response.status_code == 200
    result = response.json()["investigation"]
    assert result["metrics"]["cpu_usage_percent"] == 91
    assert result["source_status"] == {
        "host_metrics": "available",
        "cloudwatch": "not_configured",
        "prometheus": "partial",
        "loki": "available",
    }
    assert result["logs"] == [
        "password=[REDACTED] Bearer [REDACTED]"
    ]
    assert "hidden" not in captured_prompt["contents"]
    assert "private-token" not in captured_prompt["contents"]
    assert (
        captured_prompt["config"]["response_schema"]
        is service.InvestigationDraft
    )
    assert captured_prompt["config"]["max_output_tokens"] == 1024
    assert captured_prompt["config"]["thinking_config"] == {
        "thinking_level": "LOW"
    }
    assert captured_prompt["client_options"]["http_options"] == {
        "timeout": 30_000,
        "retry_options": {"attempts": 1},
    }
    assert result["recommendations"][0]["approval_status"] == "PENDING"


def test_investigation_uses_parsed_gemini_response(monkeypatch):
    import app.services.investigation_service as service

    monkeypatch.setattr(service, "GEMINI_API_KEY", "test-key")
    parsed_response = {
        "summary": "CPU pressure detected",
        "root_cause": "High process CPU usage",
        "confidence": 80,
        "evidence": ["Prometheus reports high CPU"],
        "recommendations": [
            {
                "title": "Inspect top processes",
                "description": "Review CPU-heavy processes before action.",
                "risk_level": "LOW",
            }
        ],
    }

    class FakeModels:
        def generate_content(self, **kwargs):
            return SimpleNamespace(text=None, parsed=parsed_response)

    monkeypatch.setattr(
        service.genai,
        "Client",
        lambda **_: SimpleNamespace(models=FakeModels()),
    )
    state = {
        "incident": {},
        "metrics": {},
        "logs": [],
        "source_status": {},
        "result": {},
    }

    assert service._diagnose(state) == {"result": parsed_response}


def test_gemini_timeout_returns_actionable_error(monkeypatch):
    import app.services.investigation_service as service

    monkeypatch.setattr(service, "GEMINI_API_KEY", "test-key")

    class FakeModels:
        def generate_content(self, **kwargs):
            raise service.httpx.ReadTimeout("request timed out")

    monkeypatch.setattr(
        service.genai,
        "Client",
        lambda **_: SimpleNamespace(models=FakeModels()),
    )
    state = {
        "incident": {},
        "metrics": {},
        "logs": [],
        "source_status": {},
        "result": {},
    }

    with pytest.raises(
        service.InvestigationProviderError,
        match="timed out after 30 seconds",
    ):
        service._diagnose(state)


def test_log_redaction_removes_common_credentials():
    from app.services.investigation_service import redact_log_line

    result = redact_log_line(
        'password="private" Authorization: Bearer abc.def '
        'key=AKIA1234567890ABCDEF'
    )

    assert "private" not in result
    assert "abc.def" not in result
    assert "AKIA1234567890ABCDEF" not in result


@pytest.mark.parametrize(
    ("code", "status", "expected_detail"),
    [
        (504, "DEADLINE_EXCEEDED", "inference deadline expired"),
        (429, "RESOURCE_EXHAUSTED", "quota or rate limit exceeded"),
        (403, "PERMISSION_DENIED", "Verify the API key"),
    ],
)
def test_gemini_api_failures_return_actionable_errors(
    monkeypatch,
    code,
    status,
    expected_detail,
):
    import app.services.investigation_service as service

    monkeypatch.setattr(service, "GEMINI_API_KEY", "test-key")

    class FakeModels:
        def generate_content(self, **kwargs):
            raise service.APIError(
                code,
                {
                    "error": {
                        "code": code,
                        "status": status,
                        "message": "provider details",
                    }
                },
            )

    monkeypatch.setattr(
        service.genai,
        "Client",
        lambda **_: SimpleNamespace(models=FakeModels()),
    )
    state = {
        "incident": {},
        "metrics": {},
        "logs": [],
        "source_status": {},
        "result": {},
    }

    with pytest.raises(
        service.InvestigationProviderError,
        match=expected_detail,
    ):
        service._diagnose(state)


def test_approval_is_audited_and_does_not_execute(client):
    db = SessionLocal()
    incident = Incident(
        incident_type="HIGH_CPU_USAGE",
        severity="WARNING",
        message="CPU usage is above threshold",
        status="OPEN",
    )
    db.add(incident)
    db.flush()
    investigation = IncidentInvestigation(
        incident_id=incident.id,
        provider="gemini",
        summary="High CPU observed",
        root_cause="Unknown",
        confidence=30,
        evidence_json="[]",
        metrics_json="{}",
        logs_json="[]",
        source_status_json="{}",
    )
    db.add(investigation)
    db.flush()
    recommendation = RemediationRecommendation(
        investigation_id=investigation.id,
        title="Review CPU-intensive processes",
        description="Inspect process metrics before taking action.",
        risk_level="LOW",
    )
    db.add(recommendation)
    db.commit()
    recommendation_id = recommendation.id
    incident_id = incident.id
    db.close()

    response = client.post(
        f"/remediations/{recommendation_id}/approve",
    )

    assert response.status_code == 200
    assert "No action was executed" in response.json()["message"]
    audit = client.get(f"/incidents/{incident_id}/audit").json()
    assert audit["history"][0]["action"] == "REMEDIATION_APPROVED"

    duplicate = client.post(
        f"/remediations/{recommendation_id}/approve",
    )
    assert duplicate.status_code == 409


def _create_recommendation():
    db = SessionLocal()
    incident = Incident(
        incident_type="HIGH_CPU_USAGE",
        severity="WARNING",
        message="CPU usage is above threshold",
        status="OPEN",
    )
    db.add(incident)
    db.flush()
    investigation = IncidentInvestigation(
        incident_id=incident.id,
        provider="gemini",
        summary="High CPU observed",
        root_cause="Unknown",
        confidence=30,
        evidence_json="[]",
        metrics_json="{}",
        logs_json="[]",
        source_status_json="{}",
    )
    db.add(investigation)
    db.flush()
    recommendation = RemediationRecommendation(
        investigation_id=investigation.id,
        title="Restart the CloudPilot backend",
        description="A human-approved restart proposal.",
        risk_level="LOW",
    )
    db.add(recommendation)
    db.commit()
    recommendation_id = recommendation.id
    db.close()
    return recommendation_id


def test_execution_requires_approval_and_submits_only_allowlisted_action(
    client,
    monkeypatch,
):
    import app.services.remediation_service as service

    recommendation_id = _create_recommendation()
    submitted = []
    monkeypatch.setattr(
        service,
        "_submit_restart",
        lambda: submitted.append("fixed-restart") or "command-123",
    )

    unapproved = client.post(
        f"/remediations/{recommendation_id}/execute",
        json={"action": "restart_cloudpilot_backend"},
    )
    assert unapproved.status_code == 409
    assert submitted == []

    approved = client.post(
        f"/remediations/{recommendation_id}/approve",
    )
    assert approved.status_code == 200
    executed = client.post(
        f"/remediations/{recommendation_id}/execute",
        json={"action": "restart_cloudpilot_backend"},
    )

    assert executed.status_code == 200
    assert executed.json()["execution"]["status"] == "SUBMITTED"
    assert executed.json()["execution"]["command_id"] == "command-123"
    assert submitted == ["fixed-restart"]

    duplicate = client.post(
        f"/remediations/{recommendation_id}/execute",
        json={"action": "restart_cloudpilot_backend"},
    )
    assert duplicate.status_code == 409


def test_invalid_remediation_actions_are_rejected(client):
    recommendation_id = _create_recommendation()
    response = client.post(
        f"/remediations/{recommendation_id}/execute",
        json={"action": "arbitrary_shell_command"},
    )

    assert response.status_code == 422


def test_production_api_requires_operator_bearer_token(client, monkeypatch):
    import app.main as main

    monkeypatch.setattr(main, "APP_ENV", "production")
    monkeypatch.setattr(main, "CLOUDPILOT_API_TOKEN", "test-token")

    unauthorized = client.get("/incidents/")
    authorized = client.get(
        "/incidents/",
        headers={"Authorization": "Bearer test-token"},
    )
    health = client.get("/health")

    assert unauthorized.status_code == 401
    assert authorized.status_code == 200
    assert health.status_code == 200


def test_alertmanager_notifications_create_and_resolve_incidents(client):
    firing = client.post(
        "/alerts/alertmanager",
        json={
            "status": "firing",
            "alerts": [
                {
                    "status": "firing",
                    "labels": {
                        "alertname": "HighCPUUsage",
                        "severity": "warning",
                    },
                    "annotations": {"summary": "CPU high"},
                }
            ],
        },
    )
    repeated = client.post(
        "/alerts/alertmanager",
        json={
            "status": "firing",
            "alerts": [
                {
                    "status": "firing",
                    "labels": {
                        "alertname": "HighCPUUsage",
                        "severity": "warning",
                    },
                    "annotations": {"summary": "CPU high"},
                }
            ],
        },
    )
    resolved = client.post(
        "/alerts/alertmanager",
        json={
            "status": "resolved",
            "alerts": [
                {
                    "status": "resolved",
                    "labels": {
                        "alertname": "HighCPUUsage",
                        "severity": "warning",
                    },
                    "annotations": {"summary": "CPU recovered"},
                }
            ],
        },
    )

    assert firing.status_code == 200
    assert repeated.json()["active_incidents"] == 1
    assert resolved.json()["resolved_incidents"] == 1
    incidents = client.get("/incidents/").json()["incidents"]
    assert len(incidents) == 1
    assert incidents[0]["status"] == "RESOLVED"


def test_alertmanager_forwards_summary_to_configured_slack_webhook(
    client,
    monkeypatch,
):
    import app.routes.alerts as alerts

    captured = {}
    monkeypatch.setattr(alerts, "SLACK_WEBHOOK_URL", "https://hooks.invalid/test")

    class FakeResponse:
        def raise_for_status(self):
            return None

    def fake_post(url, **kwargs):
        captured["url"] = url
        captured["payload"] = kwargs["json"]
        return FakeResponse()

    monkeypatch.setattr(alerts.httpx, "post", fake_post)
    response = client.post(
        "/alerts/alertmanager",
        json={
            "status": "firing",
            "alerts": [
                {
                    "status": "firing",
                    "labels": {"alertname": "HighCPUUsage"},
                    "annotations": {"summary": "CPU pressure"},
                }
            ],
        },
    )

    assert response.status_code == 200
    assert response.json()["slack_notification"] == "sent"
    assert captured["url"] == "https://hooks.invalid/test"
    assert "CPU pressure" in captured["payload"]["text"]


def test_cloudwatch_collection_uses_latest_metric_sample(monkeypatch):
    import app.services.cloudwatch_service as service

    monkeypatch.setattr(service, "AWS_REGION", "us-east-1")
    monkeypatch.setattr(service, "AWS_EC2_INSTANCE_ID", "i-1234567890abcdef0")

    class FakeCloudWatch:
        def get_metric_data(self, **kwargs):
            return {
                "MetricDataResults": [
                    {
                        "Id": "ec2_cpu",
                        "Timestamps": [
                            "2026-12-07T00:02:00Z",
                            "2026-12-07T00:01:00Z",
                        ],
                        "Values": [75.0, 20.0],
                    },
                    {
                        "Id": "ec2_status_check",
                        "Timestamps": ["2026-12-07T00:02:00Z"],
                        "Values": [0.0],
                    },
                ]
            }

    monkeypatch.setattr(
        service.boto3,
        "client",
        lambda service_name, region_name: FakeCloudWatch(),
    )

    metrics = service.collect_ec2_metrics()

    assert metrics["aws_ec2_cpu_utilization_percent"] == 75
    assert metrics["aws_ec2_status_check_failed"] == 0
    assert metrics["aws_ec2_source_status"] == "available"


def test_ec2_thresholds_create_distinct_incidents():
    from app.services.incident_detector import detect_incidents

    incidents = detect_incidents(
        {
            "cpu_usage_percent": 20,
            "memory_usage_percent": 20,
            "disk_usage_percent": 20,
            "aws_ec2_cpu_utilization_percent": 91,
            "aws_ec2_status_check_failed": 1,
        }
    )

    assert {incident["type"] for incident in incidents} == {
        "HIGH_EC2_CPU_USAGE",
        "EC2_STATUS_CHECK_FAILED",
    }


def test_ssm_restart_uses_a_fixed_command_and_configured_target(monkeypatch):
    import app.services.remediation_service as service

    captured = {}
    monkeypatch.setattr(service, "AWS_REGION", "us-east-1")
    monkeypatch.setattr(
        service,
        "AWS_EC2_INSTANCE_ID",
        "i-1234567890abcdef0",
    )
    monkeypatch.setattr(service, "CLOUDPILOT_API_HOST_PORT", "8001")
    monkeypatch.setattr(
        service,
        "CLOUDPILOT_DEPLOY_PATH",
        "/opt/cloudpilot",
    )

    class FakeSSM:
        def send_command(self, **kwargs):
            captured.update(kwargs)
            return {"Command": {"CommandId": "ssm-command-1"}}

    monkeypatch.setattr(
        service.boto3,
        "client",
        lambda service_name, region_name: FakeSSM(),
    )

    command_id = service._submit_restart()

    assert command_id == "ssm-command-1"
    assert captured["InstanceIds"] == ["i-1234567890abcdef0"]
    assert captured["DocumentName"] == "AWS-RunShellScript"
    assert captured["Parameters"]["workingDirectory"] == ["/opt/cloudpilot"]
    assert captured["Parameters"]["commands"] == [
        f"{service.RESTART_BACKEND_COMMAND} && "
        "curl --fail --silent --show-error --retry 8 --retry-delay 2 "
        "--connect-timeout 2 --max-time 5 "
        "http://127.0.0.1:8001/health"
    ]
