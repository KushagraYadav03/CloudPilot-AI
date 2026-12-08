# CloudPilot AI

CloudPilot AI monitors host and application health, creates and audits
incidents, and can investigate incidents with Gemini and LangGraph. It collects
local CPU, memory, and disk metrics; optional CloudWatch metrics cover a
configured EC2 instance's CPU and AWS status checks. For an AWS-free local
demo, Node Exporter and cAdvisor provide Linux host/VM and container metrics to
Prometheus. Grafana visualizes the metrics, Alloy ships backend logs to Loki,
and Alertmanager forwards alerts to the API. An optional Slack incoming
webhook sends alert summaries.

AI investigations require explicit consent before incident context is sent to
Google Gemini. Common credential patterns are redacted, but redaction is not
exhaustive. AI recommendations never supply executable commands. A separate
human approval and execution step can submit exactly one fixed AWS action:
restarting the CloudPilot `backend` Compose service on the configured EC2
instance through Systems Manager. For a local-only demo, an operator can run
the fixed host-side restart helper after approving an incident. No arbitrary
AI-generated command is executed.

## Predictive incident ML

CloudPilot stores each monitoring cycle as a metric snapshot and calculates
15-minute incident forecasts for CPU, memory, disk, and optional EC2 CPU.
With fewer than 20 eligible snapshots, the API uses a conservative fallback
scoring model. It then uses logistic regression as the small-data baseline,
and upgrades to HistGradientBoosting only when the chronological training
portion contains at least 60 samples. The Streamlit Overview tab displays the
highest-risk forecast and per-signal risk bars.

The model lifecycle also includes:

- chronological 80/20 backtesting for each incident target
- precision, recall, F1, accuracy, ROC-AUC, PR-AUC, Brier score, and
  confusion-matrix evaluation
- versioned `joblib` model artifacts with JSON lineage metadata
- 360-minute scheduled retraining, configurable via
  `MODEL_RETRAIN_INTERVAL_MINUTES`
- operator-triggered retraining from Streamlit and
  `POST /monitoring/predictions/retrain`
- z-score drift signals and normalized feature-importance output

Rule-derived threshold labels are not claimed as real incident outcomes.
Representative validation becomes production-grade with observed incidents
and future-confirmed labels.

Additional ML lifecycle:

- Sigmoid probability calibration where the holdout is large enough
- Optuna hyperparameter search with expanding time-series cross-validation
- SHAP explanations where the installed estimator supports them
- Random Forest, HistGradientBoosting, Logistic Regression, and optional
  XGBoost chronological benchmarks
- Local and model-based feature-contribution display for predictions
- Recorded prediction/actual-outcome monitoring dataset
- Automatic resolution against future incidents
- Reproducible benchmark data generator:

  ```powershell
  python .\scripts\generate_ml_benchmark_data.py
  ```

Predictions are shadow mode only: they are visible for operator review and are
never used to create incidents or execute remediation automatically.

The benchmark endpoints and data are reproducible but are not substitutes for
real incident-labelled production validation.

## Local demo with Docker Compose

1. Copy `.env.example` to `.env`. Set unique URL-safe values for
   `POSTGRES_PASSWORD` and    `GRAFANA_ADMIN_PASSWORD`. For Gemini investigation,
   configure `GEMINI_API_KEY`; `GEMINI_MODEL` defaults to
   `gemini-3.5-flash-lite` for low-latency investigations. Do not commit
   `.env` or send the key in chat.
   Local mode defaults to `APP_ENV=development` and is intended for localhost
   only.
2. From the repository root, start the app and observability stack:

   ```powershell
   docker compose -f docker-compose.yml -f docker-compose.observability.yml up --build
   ```

3. Open:
   - Streamlit: `http://localhost:8502`
   - FastAPI docs: `http://localhost:8001/docs`
   - Grafana: `http://localhost:3000` (user `admin`)
   - Prometheus: `http://localhost:9090`
   - Alertmanager: `http://localhost:9093`

Check service health and logs:

```powershell
docker compose -f docker-compose.yml -f docker-compose.observability.yml ps
docker compose -f docker-compose.yml -f docker-compose.observability.yml logs --tail 100 backend
```

The API, frontend, Grafana, Prometheus, and Alertmanager host ports bind to
`127.0.0.1`. PostgreSQL is available only on the private Compose network;
observability and database data use named Docker volumes. Do not use
`docker compose down -v` unless you intend to delete that data.

### AWS-free local monitoring and remediation

| AWS capability | Local demo alternative |
| --- | --- |
| EC2 application host | CloudPilot Docker Compose services |
| CloudWatch alarms/metrics | Prometheus metrics, scrape targets, and alert rules |
| CloudWatch Logs | Alloy collection and Loki storage/query |
| EC2/container resource metrics | Node Exporter and cAdvisor |
| AWS deployment | Local Docker Compose build and startup |
| SSM auto-remediation | Fixed, operator-confirmed Python/Docker restart helper |

The observability Compose file starts Node Exporter and cAdvisor alongside
Prometheus. Node Exporter provides Linux host/VM CPU, memory, and disk metrics;
cAdvisor provides container CPU and memory metrics. Prometheus alert rules
turn threshold breaches into incidents, while Grafana includes host and
container panels. On Docker Desktop for Windows, Linux exporters report the
Docker Linux VM/container environment, not native Windows host counters.
Docker Desktop storage/runtime details can also limit cAdvisor to aggregate
metrics; the cAdvisor target may be healthy even when per-container series are
unavailable. On a Linux Docker host, cAdvisor can report per-container metrics.

The local restart helper avoids mounting the Docker socket into the backend.
After reviewing and approving an incident, run this from the repository root
in PowerShell and type `RESTART` when prompted:

```powershell
python .\scripts\restart_local_backend.py
```

It restarts only the Compose `backend` service and checks `/health`. This
operator-run helper is separate from the AWS SSM execution API; it does not
execute automatically from an AI recommendation or read the API approval
record. Use it only after reviewing the incident and approving the action.

### Optional local auth, AWS metrics, and alerts

For a protected deployment, set `APP_ENV=production` and
`CLOUDPILOT_API_TOKEN` in `.env`. Generate a token locally with:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

The Streamlit sign-in form asks for this token; the backend requires it as a
Bearer token for API routes. `/health`, `/metrics`, and the internal
Alertmanager receiver are the only unauthenticated paths. Production mode
refuses to start without a token.

Compose uses localhost ports `8001` and `8502` by default to avoid common local
development servers on `8000` and `8501`. Override these with
`CLOUDPILOT_API_HOST_PORT` and `CLOUDPILOT_FRONTEND_HOST_PORT` if needed.

To collect EC2 metrics and enable the approved restart action, set
`AWS_REGION` and `AWS_EC2_INSTANCE_ID`. The backend uses the standard AWS SDK
credential chain; on EC2, attach an instance profile rather than storing AWS
access keys in `.env`. CloudWatch's standard EC2 metrics provide CPU and
instance status checks; memory/disk CloudWatch metrics require a separately
installed/configured CloudWatch Agent. Set `CLOUDPILOT_DEPLOY_PATH` to the
directory on the instance containing both Compose files (default
`/opt/cloudpilot`).

Set `SLACK_WEBHOOK_URL` to a Slack incoming webhook URL to receive alert
summaries. Keep it secret. Without it, Prometheus alerts are still stored as
incidents and visible in the dashboard.

## Run without Docker

Install backend requirements:

```powershell
cd backend
python -m pip install -r requirements.txt
$env:DATABASE_URL = "sqlite:///./cloudpilot.db"
$env:MONITORING_ENABLED = "true"
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8001
```

In another terminal, install frontend dependencies and start Streamlit:

```powershell
cd C:\Users\kusha\Desktop\CloudPilot-AI
python -m pip install -r frontend\requirements.txt
$env:CLOUDPILOT_API_URL = "http://127.0.0.1:8001"
python -m streamlit run frontend\streamlit_app.py --server.address 127.0.0.1 --server.port 8502
```

Open:

- Frontend: `http://127.0.0.1:8502`
- Backend API docs: `http://127.0.0.1:8001/docs`
- Health: `http://127.0.0.1:8001/health`

Configure `GEMINI_API_KEY` in the environment or repository-root `.env` for AI
investigation. `DATABASE_URL` accepts a SQLAlchemy URL; SQLite is the local
default.

## Main API

- `GET /health` checks API and database readiness.
- `GET /monitoring/metrics` collects local and optional EC2 metrics and detects
  threshold incidents.
- `GET /monitoring/predictions` returns the 15-minute forecast, drift signals,
  evaluation metadata, and prediction-outcome monitoring.
- `POST /monitoring/predictions/retrain` trains/evaluates available targets and
  writes versioned model artifacts.
- `GET /monitoring/predictions/evaluation` returns saved evaluation metadata.
- `GET /monitoring/predictions/benchmark` compares supported classifiers with
  chronological validation.
- `POST /monitoring/predictions/outcomes/resolve` resolves predictions once
  their horizon has elapsed and matching incidents can be checked.
- `GET /metrics` exposes Prometheus application and infrastructure metrics.
- `/incidents/` lists incidents; incident routes support status transitions,
  severity updates, statistics, and audit history.
- `POST /incidents/{id}/investigate` gathers current metrics plus Prometheus
  and Loki context, then stores Gemini analysis and proposals.
- `GET /incidents/{id}/investigations` returns saved investigations.
- `POST /remediations/{id}/approve` records operator approval only.
- `POST /remediations/{id}/execute` requires approval and submits only the
  fixed CloudPilot backend restart via SSM.
- `GET /remediations/{id}/execution` refreshes the latest SSM execution status.

## Tests and CI

```powershell
cd backend
python -m pip install -r requirements.txt
python -m pytest -q
```

GitHub Actions runs backend tests and builds both Docker images on pushes to
`main` and pull requests.

## Optional AWS EC2 deployment via GitHub Actions

The deployment job is skipped unless the repository variable
`AWS_DEPLOY_ENABLED` is exactly `true`. Before enabling it, configure:

- GitHub secret `AWS_DEPLOY_ROLE_ARN`: an IAM role trusted for GitHub Actions
  OIDC from this repository and the `main` branch.
- GitHub repository variables `AWS_REGION`, `AWS_EC2_INSTANCE_ID`, and
  `AWS_ECR_REGISTRY` (for example, `123456789012.dkr.ecr.us-east-1.amazonaws.com`).
- If the EC2 `.env` uses non-default host ports, set matching
  `CLOUDPILOT_API_HOST_PORT` and `CLOUDPILOT_FRONTEND_HOST_PORT` repository
  variables.
- ECR repositories named `cloudpilot-ai-backend` and
  `cloudpilot-ai-frontend`.
- An EC2 instance with Docker Compose v2, `curl`, the SSM Agent, a working
  instance profile, and the repository checked out at `/opt/cloudpilot`.
  Configure `/opt/cloudpilot/.env` with production `APP_ENV`, a strong
  `CLOUDPILOT_API_TOKEN`, database and Grafana passwords, AWS region/instance
  ID, and any optional Gemini/Slack settings before the first deployment.
- The EC2 instance profile must include `AmazonSSMManagedInstanceCore`,
  read-only ECR pull permissions, `cloudwatch:GetMetricData`, and scoped SSM
  `SendCommand`/`GetCommandInvocation` access for the restart action. The GitHub
  OIDC role needs ECR image push permissions plus scoped SSM
  `SendCommand`/`GetCommandInvocation` access for the target instance.

On each successful `main` push, Actions tests the code, builds and pushes
commit-tagged images, asks SSM to pull and start them, then checks the API and
Streamlit health endpoints. GitHub Actions uses OIDC; no long-lived AWS access
keys are stored in GitHub or this repository.

The app's host ports stay bound to localhost. Use an SSH/SSM tunnel for an
operator demo, or put Streamlit behind a TLS reverse proxy and restrict
security-group access. Do not expose the API, Grafana, Prometheus, or
Alertmanager directly to the public internet. This repository does not create
an AWS account, EC2 instance, IAM role, ECR repositories, DNS, TLS certificate,
or security group. A live cloud deployment cannot succeed until those
account-specific resources are configured.
