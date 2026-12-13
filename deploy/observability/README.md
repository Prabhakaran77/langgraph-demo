# NEXUS observability

The application exposes dependency-free Prometheus metrics at `GET /metrics`
and optional OpenTelemetry spans over OTLP/HTTP.

| Signal | Where |
| --- | --- |
| Metrics | `GET /metrics` (Prometheus text exposition) |
| Health / readiness | `GET /api/health`, `GET /api/ready` |
| Platform status | `GET /api/platform/catalog` (admin) |
| Audit trail | `GET /api/platform/audit` (admin) |
| Traces | OTLP endpoint configured through `OTEL_EXPORTER_OTLP_ENDPOINT` |

## Metrics contract

Metric names and labels are low-cardinality. Tenant, session, principal, and raw
URL values are never labels.

| Metric | Type | Purpose |
| --- | --- | --- |
| `nexus_http_requests_total` | counter | method/route/status request volume |
| `nexus_http_request_duration_seconds` | histogram | request latency |
| `nexus_http_in_flight_requests` | gauge | concurrent requests |
| `nexus_tool_calls_total` | counter | tool name/outcome |
| `nexus_job_events_total` | counter | submit/cancel/retry/run/recover |
| `nexus_jobs_worker_running` | gauge | in-process worker liveness |
| `nexus_auth_events_total` | counter | login/logout outcome |
| `nexus_mcp_calls_total` | counter | external MCP server/outcome |
| `nexus_retrieval_queries_total` | counter | KB retrieval success/error |
| `nexus_provider_requests_total` | counter | LLM provider/model/outcome |
| `nexus_provider_tokens_total` | counter | input/output tokens |
| `nexus_provider_cost_usd_total` | counter | LLM cost in USD |
| `nexus_errors_total` | counter | sanitized component/error type |

Protect the scrape endpoint when it is reachable beyond a private network:

```bash
export NEXUS_METRICS_TOKEN="$(openssl rand -hex 32)"
# Prometheus: Authorization: Bearer <token> or X-Metrics-Token: <token>
```

Do not commit the token. Store it in the platform secret manager or a
secret-mounted file.

## Local stack

```bash
docker compose -f deploy/observability/docker-compose.observability.yml up -d
open http://localhost:9090   # Prometheus targets/rules
open http://localhost:3000   # Grafana, NEXUS dashboard pre-provisioned
```

Prometheus scrapes `host.docker.internal:8000` by default. If the API is also
running in Compose, change the target to `api:8000` and attach both services to
the same network.

## Alert rules

`alerts.yml` covers:

* 5xx ratio above 5% for 10 minutes;
* p95 latency above 2.5 seconds for 10 minutes;
* failed or interrupted background jobs;
* stale-worker recovery events;
* the in-process worker not running;
* elevated tool failures/denials;
* elevated authentication failures;
* external MCP failures (possible open circuit);
* LLM provider failures;
* general application errors.

Alerts are intentionally severity-split into `page`, `ticket`, and `security`.
Tune thresholds per environment; do not ship the demo thresholds unchanged to a
high-traffic production tenant.

## Runbook

### `/metrics` returns 401

`NEXUS_METRICS_TOKEN` is set. Configure the scraper with the same secret. Do not
disable the token on a public host.

### Job alerts fire

1. `GET /api/platform/jobs?status=failed` and inspect `error`, `attempts`, and
   `worker_id`.
2. Check `GET /api/platform/audit` for `job.failed`/`job.recover` events.
3. For `interrupted` jobs, verify the side effects of the last attempt before
   using `POST /api/platform/jobs/{id}/retry`. A retry is not automatically safe
   for non-idempotent work.
4. If the worker is down, confirm `NEXUS_JOBS_WORKER` and process liveness.
   Start a dedicated worker or restart the API process.

### Authentication alerts fire

1. Confirm the identity provider discovery/JWKS endpoints are reachable.
2. Check `auth.login` audit outcomes and `GET /api/health` auth mode.
3. Rotate the session secret if cookie tampering is suspected; this invalidates
   all existing sessions.
4. Never enable a local fallback while OIDC is configured.

### MCP alerts fire

1. `GET /api/platform/mcp` reports server status and breaker state.
2. Check the host allowlist, DNS/IP resolution, TLS certificate, and bearer
   token environment variable.
3. The breaker opens after repeated failures; wait for the cooldown or restart
   after correcting configuration.

### Provider alerts fire

1. Check the provider status page and quota.
2. Verify the configured key environment variable without printing it.
3. The LLM executor can fall back to another available model within budget;
   inspect `GET /api/platform/catalog` for routing/cache status.
4. Cost alerts should be tuned from `nexus_provider_cost_usd_total`; no
   performance claim is made by this stack.

## Production notes

* Scrape every instance; the registry is process-local.
* Aggregate with Prometheus/Thanos or the managed equivalent.
* Keep OpenTelemetry status honest: if the SDK or endpoint is absent the app
  reports `enabled: false` with a reason rather than inventing spans.
* Ship audit events to immutable storage if required by policy; SQLite audit is
  durable but local to the instance.
