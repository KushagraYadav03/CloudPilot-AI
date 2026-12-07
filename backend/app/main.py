
from fastapi import FastAPI

from app.core.database import engine, Base
from app import models

from app.routes.monitoring import router as monitoring_router
from app.routes.prometheus import router as prometheus_router
from app.routes.incidents import router as incidents_router

Base.metadata.create_all(bind=engine)

app = FastAPI(
    title="CloudPilot AI",
    description="AI-Powered DevOps Incident Detection & Auto-Remediation Platform",
    version="1.0.0"
)


@app.get("/")
def home():
    return {
        "message": "Welcome to CloudPilot AI",
        "status": "running"
    }


@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "service": "CloudPilot AI"
    }


app.include_router(monitoring_router)
app.include_router(prometheus_router)
app.include_router(incidents_router)
