# NEXUS Deployment and Operations

- **Status:** packaging implemented; no cloud deployment performed
- **Date:** 2026-12-13
- **Scope:** local startup, containers, CI, health/readiness, configuration,
  rollback, and the external steps that require owner approval.

No production deployment, DNS change, or cloud resource was created by this
work. Commands below are runnable runbooks, not claims of a live environment.

---

## 1. Local development

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt

cp .env.example .env          # fill in local values; never commit .env
python init_db.py
python build_knowledge_base.py
python web_app.py             # http://127.0.0.1:8000
```

Frontend development:

```bash
cd frontend
npm ci
npm run dev                   # Vite proxies /api to :8000
```

Validation:

```bash
.venv/bin/pytest -o addopts='' -q
.venv/bin/ruff check support_agent tests experiments web_app.py tech_support_agent.py scripts
cd frontend && npm run lint && npm test && npm run build
```

---

## 2. Containers

```bash
# backend
docker build -t nexus-api .

# frontend
docker build -t nexus-web ./frontend

# local stack (Postgres + API + web)
POSTGRES_PASSWORD=local-only docker compose up --build
```

| Service | Port | Notes |
| --- | --- | --- |
| `api` | `127.0.0.1:8000` | Non-root user, `/api/health` healthcheck |
| `web` | `127.0.0.1:8080` | nginx static build, proxies `/api` to `api:8000` |
| `postgres` | `127.0.0.1:5432` | pgvector image, password required |

The backend image runs `uvicorn web_app:app`. Any missing provider credential
fails fast at startup; that is intentional so a demo never silently uses a
different model.

---

## 3. Configuration

| Variable | Purpose | Secret |
| --- | --- | --- |
| `GEMINI_API_KEY` | Gemini chat/embeddings | yes |
| `GEMINI_MODEL` | Chat model name | no |
| `DATABASE_URL` | PostgreSQL/pgvector | yes |
| `SUPPORT_DB_PATH` | SQLite demo DB | no |
| `RETRIEVAL_BACKEND` | `faiss` or `pgvector` | no |
| `RETRIEVAL_TENANT_ID` | Local trusted tenant | no |
| `RETRIEVAL_PRINCIPAL_ID` | Local trusted principal | no |
| `RETRIEVAL_ACL_TAGS` | Local trusted ACL tags | no |
| `LANGSMITH_API_KEY` | Tracing | yes |
| `ALLOW_LIVE_PROVIDER_CALLS` | Explicit live-provider permission | no |
| `WEB_HOST` / `WEB_PORT` | Bind address | no |
| `WEB_RATE_LIMIT_PER_MINUTE` | Per-access fixed-window limit (default 120) | no |
| `AWS_BEARER_TOKEN_BEDROCK` | Bedrock adapter | yes |
| `AZURE_OPENAI_API_KEY` / `AZURE_OPENAI_ENDPOINT` | Azure adapter | yes |
| `VERTEX_API_KEY` / `VERTEX_ENDPOINT` | Vertex adapter | yes |

Secrets belong in a managed secret store (Cloud Run Secret Manager, AWS Secrets
Manager, Azure Key Vault) or the local `.env`, which is gitignored. The frontend
never receives any of these values.

---

## 4. Health and readiness

```bash
curl -s http://127.0.0.1:8000/api/health
curl -s http://127.0.0.1:8000/api/ready
```

- `/api/health` — liveness plus model, tracing, demo, and platform availability.
- `/api/ready` — agent, session store, and platform composition checks.
- Container healthchecks call `/api/health`.

Structured turn logs are emitted by `support_agent/observability.py` with
request/turn correlation IDs. They never include prompts or raw tool outputs.

---

## 5. CI

`.github/workflows/ci.yml` runs on every push and pull request:

1. Ruff.
2. Repository secret scan.
3. Full backend test suite.
4. Offline evaluation gate.
5. Offline performance smoke.
6. LangGraph framework parity baseline.
7. Frontend lint, Vitest, production build.
8. Backend and frontend container builds.

No live provider, cloud credential, or database secret is required for CI.

---

## 6. Cloud Run runbook (not executed)

Prerequisites: a GCP project, Artifact Registry, Cloud SQL for PostgreSQL with
pgvector, Secret Manager entries, and an owner-approved change window.

```bash
# build and push
gcloud builds submit --tag REGION-docker.pkg.dev/PROJECT/nexus/api:COMMIT

# deploy with managed secrets
gcloud run deploy nexus-api \
  --image REGION-docker.pkg.dev/PROJECT/nexus/api:COMMIT \
  --region REGION \
  --min-instances 0 --max-instances 4 \
  --memory 1Gi --cpu 1 \
  --set-secrets GEMINI_API_KEY=gemini-key:latest,DATABASE_URL=database-url:latest \
  --allow-unauthenticated=false
```

Frontend can be served by Cloud Run (nginx image) or Cloud Storage + CDN. Set the
API URL at build time or proxy through the same origin.

**Rollback:** Cloud Run keeps immutable revisions. Route 100% of traffic to the
previous revision, verify `/api/ready`, then investigate:

```bash
gcloud run services update-traffic nexus-api --to-revisions PREVIOUS=100
```

**Promotion:** dev → staging → production with the same image digest. Run the
evaluation gate and smoke chat turn in each environment before promotion.

---

## 7. Cost and budgets

- Offline demos use `DeterministicProvider` and cost `$0`.
- `ModelRouter.max_cost_usd` rejects requests whose estimated cost exceeds the
  configured ceiling.
- `CostTracker` records per-task token/cost and reports `within_budget`.
- Recommended cloud controls: budget alert at 50/80/100%, maximum instances,
  request timeouts, and a per-environment model allowlist.

---

## 8. Incident response (summary)

1. Contain: scale to zero or disable the affected endpoint.
2. Preserve: export audit events, structured logs, and the image digest.
3. Rotate: revoke the exposed credential, issue a new one, update the secret.
4. Eradicate: patch, rebuild, and rerun secret scan and tests.
5. Recover: deploy the fixed revision, verify readiness, run a smoke turn.
6. Review: record timeline, root cause, and follow-up actions in `PROGRESS.md`.

Full policy: `docs/SECURITY_GOVERNANCE.md`.
