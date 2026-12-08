import os
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[2]
PROJECT_DIR = BACKEND_DIR.parent
LOGS_DIR = BACKEND_DIR / "logs"
load_dotenv(PROJECT_DIR / ".env")

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    f"sqlite:///{(BACKEND_DIR / 'cloudpilot.db').as_posix()}",
)
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
APP_ENV = os.getenv("APP_ENV", "development").lower()
CLOUDPILOT_API_TOKEN = os.getenv("CLOUDPILOT_API_TOKEN", "")
OPERATOR_NAME = os.getenv("OPERATOR_NAME", "cloudpilot-operator")
CLOUDPILOT_API_HOST_PORT = os.getenv("CLOUDPILOT_API_HOST_PORT", "8001")
MONITORING_ENABLED = os.getenv("MONITORING_ENABLED", "true").lower() == "true"
MONITORING_INTERVAL_SECONDS = max(
    5, int(os.getenv("MONITORING_INTERVAL_SECONDS", "15"))
)
PREDICTION_HORIZON_SECONDS = max(
    300, int(os.getenv("PREDICTION_HORIZON_SECONDS", "900"))
)
PREDICTION_MODEL_DIR = os.getenv(
    "PREDICTION_MODEL_DIR",
    str(BACKEND_DIR / "models"),
)
MODEL_RETRAIN_INTERVAL_MINUTES = max(
    60, int(os.getenv("MODEL_RETRAIN_INTERVAL_MINUTES", "360"))
)
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
AWS_REGION = os.getenv("AWS_REGION", os.getenv("AWS_DEFAULT_REGION", ""))
AWS_EC2_INSTANCE_ID = os.getenv("AWS_EC2_INSTANCE_ID", "")
CLOUDPILOT_DEPLOY_PATH = os.getenv(
    "CLOUDPILOT_DEPLOY_PATH", "/opt/cloudpilot"
)
CLOUDWATCH_LOOKBACK_MINUTES = max(
    5, int(os.getenv("CLOUDWATCH_LOOKBACK_MINUTES", "10"))
)
SLACK_WEBHOOK_URL = os.getenv("SLACK_WEBHOOK_URL", "")
PROMETHEUS_URL = os.getenv("PROMETHEUS_URL", "http://localhost:9090").rstrip("/")
LOKI_URL = os.getenv("LOKI_URL", "http://localhost:3100").rstrip("/")
CORS_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "CORS_ORIGINS", "http://localhost:8501"
    ).split(",")
    if origin.strip()
]
