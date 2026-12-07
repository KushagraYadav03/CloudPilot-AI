
import asyncio
import hmac
import time
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from prometheus_client import Counter, Histogram
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import (
    APP_ENV,
    CLOUDPILOT_API_TOKEN,
    CORS_ORIGINS,
    MONITORING_ENABLED,
    OPERATOR_NAME,
)
from app.core.database import engine, Base, get_db
from app.core.logging_config import configure_logging
from app import models

from app.routes.monitoring import router as monitoring_router
from app.routes.prometheus import router as prometheus_router
from app.routes.incidents import router as incidents_router
from app.routes.investigations import router as investigations_router
from app.routes.alerts import router as alerts_router
from app.services.monitoring_worker import run_monitoring_loop

configure_logging()

if APP_ENV == "production" and not CLOUDPILOT_API_TOKEN:
    raise RuntimeError(
        "CLOUDPILOT_API_TOKEN must be configured when APP_ENV=production."
    )

HTTP_REQUESTS = Counter(
    "cloudpilot_http_requests_total",
    "HTTP requests served by CloudPilot",
    ["method", "route", "status"],
)
HTTP_REQUEST_DURATION = Histogram(
    "cloudpilot_http_request_duration_seconds",
    "HTTP request duration in seconds",
    ["method", "route"],
)


@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(bind=engine)
    monitoring_task = None
    if MONITORING_ENABLED:
        monitoring_task = asyncio.create_task(run_monitoring_loop())
    try:
        yield
    finally:
        if monitoring_task is not None:
            monitoring_task.cancel()
            try:
                await monitoring_task
            except asyncio.CancelledError:
                pass


app = FastAPI(
    title="CloudPilot AI",
    description="AI-Powered DevOps Incident Detection & Auto-Remediation Platform",
    version="1.0.0",
    lifespan=lifespan,
    docs_url=None if APP_ENV == "production" else "/docs",
    redoc_url=None if APP_ENV == "production" else "/redoc",
    openapi_url=None if APP_ENV == "production" else "/openapi.json",
)


@app.middleware("http")
async def protect_api_and_measure_requests(
    request: Request,
    call_next,
):
    started_at = time.perf_counter()
    response = None
    try:
        public_paths = {"/", "/health", "/metrics", "/alerts/alertmanager"}
        if (
            APP_ENV == "production"
            and request.url.path not in public_paths
            and request.method != "OPTIONS"
        ):
            authorization = request.headers.get("authorization", "")
            scheme, separator, supplied_token = authorization.partition(" ")
            if (
                scheme.lower() != "bearer"
                or not separator
                or not hmac.compare_digest(
                    supplied_token.encode("utf-8"),
                    CLOUDPILOT_API_TOKEN.encode("utf-8"),
                )
            ):
                response = JSONResponse(
                    status_code=401,
                    content={"detail": "Valid operator bearer token required."},
                    headers={"WWW-Authenticate": "Bearer"},
                )
            else:
                request.state.operator = OPERATOR_NAME
                response = await call_next(request)
        else:
            request.state.operator = OPERATOR_NAME
            response = await call_next(request)
        return response
    finally:
        route = request.scope.get("route")
        route_name = getattr(route, "path", "unmatched")
        status_code = response.status_code if response is not None else 500
        HTTP_REQUESTS.labels(
            method=request.method,
            route=route_name,
            status=str(status_code),
        ).inc()
        HTTP_REQUEST_DURATION.labels(
            method=request.method,
            route=route_name,
        ).observe(time.perf_counter() - started_at)


app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH"],
    allow_headers=["Content-Type", "Authorization"],
)


@app.get("/")
def home():
    return {
        "message": "Welcome to CloudPilot AI",
        "status": "running"
    }


@app.get("/health")
def health_check(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError as error:
        raise HTTPException(
            status_code=503,
            detail="Database is unavailable",
        ) from error

    return {
        "status": "healthy",
        "service": "CloudPilot AI"
    }


app.include_router(monitoring_router)
app.include_router(prometheus_router)
app.include_router(incidents_router)
app.include_router(investigations_router)
app.include_router(alerts_router)
