# NEXUS Security, Privacy, and Governance

- **Status:** controls implemented and tested offline
- **Date:** 2026-12-13
- **Scope:** authentication boundary, authorization, tenant isolation, prompt
  injection, DLP, approvals, audit, rate limiting, secrets, and framework
  mappings.

This document describes what exists in the repository. It is not a certification
and does not replace an owner security review.

---

## 1. Trust boundaries

| Boundary | Control |
| --- | --- |
| Browser → API | `access_resolver` is the authentication boundary; missing context returns 401 |
| Session | Sessions are bound to an access fingerprint; mismatches return 403 |
| Retrieval | Every hit passes `authorize_document()` for tenant + ACL before prompt, citation, log, or tool output |
| Tools | Deny-by-default registry; ACL tags, guardrails, and approvals before execution |
| MCP | Access is bound server-side at construction, never accepted from the client |
| Admin endpoints | Require the `admin` ACL tag; otherwise 403 |
| Public payloads | P0-3 allowlist projection; unknown tools become `unsupported`; evaluator internals removed |
| Secrets | Server-only environment; frontend bundles contain no credentials |

---

## 2. Authentication and authorization

`create_app(access_resolver=...)` receives the raw request after upstream
authentication (proxy, OIDC middleware, or test fixture) and must return a
`RetrievalAccess(tenant_id, principal_id, acl_tags)`. Without it, the runtime's
local context is used only for local demos. Invalid or missing context fails
closed.

Roles are represented by ACL tags:

| Capability | Required tag |
| --- | --- |
| Chat, KB search | `employee` |
| Sensitive tools | tool-specific tags (for example `admin`) + approval |
| Approval decisions, audit | `admin` |

The platform console hides admin sections from non-admin callers, and the API
enforces the same rule independently.

---

## 3. Tenant and document isolation

- Retrieval rejects cross-tenant documents before content is returned.
- Session access fingerprints prevent a session from being reused by a different
  principal or tenant.
- Memory reads filter by session, tenant, and principal together.
- Approval and audit records never accept a caller-supplied tenant.
- Public projections strip internal fields even for legacy or injected records.

Regression evidence: `tests/test_rag_access.py`, `tests/test_rag_retrieval.py`,
`tests/test_web_access.py`, `tests/test_public_boundaries.py`,
`tests/test_platform.py`.

---

## 4. Prompt injection and unsafe content

`GuardrailPipeline` inspects user or tool input for:

- instruction override (`ignore previous instructions`);
- system/developer prompt extraction;
- role hijacking and delimiter attacks;
- secret exfiltration requests;
- malware, credential theft, and destructive database commands.

Blocked requests never reach a handler and produce an audit event. Patterns are
deterministic, explainable, and covered by `tests/test_platform.py`.

This is a defense-in-depth control, not a complete prompt-injection solution.
The model prompt still treats retrieved text as untrusted context.

---

## 5. Sensitive data and DLP

`PIIDetector` detects and redacts:

- email, phone, SSN, credit-card-like numbers;
- IPv4 addresses;
- API-key-like tokens.

Redaction is applied to audit detail before persistence. Public payload
projection independently bounds snippets and removes internal metadata. Tool
outputs are summarized rather than echoed.

**Residual risk:** regex DLP cannot detect every identifier, especially free-form
names and addresses. Production should add a classifier or tokenization service
and a documented retention policy.

---

## 6. Secure tool execution and approvals

The registry enforces ACL → guardrail → approval → execution → audit. Sensitive
tools (`write`, `destructive`, and the VPN provisioning/ticket tools) require a
human approval that matches both the tool and the exact arguments. Approvals are
idempotent and cannot be reused or double-decided.

---

## 7. Audit and observability

`AuditLog` records actor, action, resource, outcome, redacted detail, and time.
Admins read it through `/api/platform/audit` or the platform console. Turn
telemetry is structured and correlated by request/turn IDs. Prompts, raw tool
output, evaluator internals, and secrets are not logged.

---

## 8. Abuse prevention

- `/api/chat`, platform evaluation, catalog, MCP, and approval decisions use a
  per-access fixed-window limiter (default 120/minute).
- Exceeding the limit returns 429 with `Retry-After`.
- Session count is bounded; expired sessions are evicted.
- Input length is bounded by request models.

A single-process limiter is intentional for the demo. Production should use a
shared Redis-backed limiter and an edge WAF.

---

## 9. Secrets and repository hygiene

- `.env`, virtualenvs, caches, generated DBs, and build output are gitignored.
- `scripts/security_scan.py` scans tracked files for high-signal key patterns and
  runs in CI.
- Provider keys previously tracked in Git remain a **blocked external action**:
  rotate them before any live use (ADR-008). This work made no live call.
- Historical `.env` blobs in commits `65667311`, `72712bc2`, and `adfe2478`
  contained `GEMINI_API_KEY` and `OPENAI_API_KEY`. Treat both as exposed, revoke
  them at the provider, and issue replacements into the deployment secret store.
  Removing the file from later commits does not revoke historical values.
- CI installs dependencies only from pinned requirement files; dependency and
  container scanning should be added with the organization's tooling
  (`pip-audit`, `npm audit`, image scanning).

---

## 10. OWASP LLM Top 10 mapping

| Risk | Control | Evidence |
| --- | --- | --- |
| LLM01 Prompt injection | Deterministic injection guard, untrusted-context prompt, tool boundaries | `guardrails.py`, `tests/test_platform.py` |
| LLM02 Insecure output handling | XSS-safe React rendering, bounded public projections | `public_payloads.py`, `normalize.ts`, frontend tests |
| LLM03 Training-data poisoning | No training; curated synthetic corpus with manifest/checksums | `docs/M4_RAG_DESIGN.md` |
| LLM04 Model DoS | Rate limits, input bounds, timeouts, bounded k | `web.py`, tool timeouts |
| LLM05 Supply chain | Pinned requirements, CI from lockfiles, secret scan | `requirements*.txt`, `ci.yml` |
| LLM06 Sensitive information disclosure | ACL filtering, DLP redaction, public projection | retrieval + platform tests |
| LLM07 Insecure plugin design | Deny-by-default registry, risk tags, approvals, MCP binding | `tool_registry.py` |
| LLM08 Excessive agency | Bounded corrections/delegations, human approval for writes | graph + approvals |
| LLM09 Overreliance | Evaluator, citations, verification labels, release gate | graph + evaluation |
| LLM10 Model theft | Managed secrets, no model weights in repo, least privilege | deployment + hygiene |

---

## 11. NIST AI RMF mapping

| Function | Practice | Repository evidence |
| --- | --- | --- |
| Govern | Documented ADRs, approval gates, audit log, owner review items | `ARCHITECTURE.md`, `PROGRESS.md`, `audit.py` |
| Map | Threat boundaries, data flows, role matrix | this document, `ARCHITECTURE.md` |
| Measure | Retrieval/answer metrics, hallucination risk, calibration, safety/ACL integration checks, benchmarks | `platform/evaluation.py`, `experiments/eval`, `experiments/perf`, `experiments/m13` |
| Manage | Release gate, incident runbook, rollback, blocked-action register | `run_eval.py`, `experiments/m13`, `docs/DEPLOYMENT.md`, `PROGRESS.md` |

---

## 12. Retention and deletion

- Memory supports scoped deletion (`MemoryStore.delete`).
- Sessions are evicted on TTL and can be deleted through the API.
- Audit events are append-only in the demo; production should define a retention
  window, export to immutable storage, and document legal-hold procedures.
- User-facing retention copy must be reviewed by the owner before launch.

---

## 13. Incident response

1. **Detect** — audit outcome anomalies, 429/403 spikes, model/provider errors.
2. **Contain** — disable the affected route, revoke the credential, scale down.
3. **Preserve** — export audit rows, structured logs, request IDs, image digest.
4. **Eradicate** — patch, rebuild, rerun tests, secret scan, and evaluation gate.
5. **Recover** — deploy the previous good revision, verify `/api/ready`, smoke a
   chat turn and an approval decision.
6. **Review** — record timeline, root cause, and owner-approved follow-ups.

---

## 14. Unresolved external actions

| Action | Owner | Status |
| --- | --- | --- |
| Rotate keys previously present in Git | Repository owner | Blocked, outstanding |
| Live provider security review | Security owner | Not started |
| Cloud secret manager provisioning | Platform owner | Not started |
| Dependency/container scanner integration | Platform owner | Not started |
| Retention/legal review | Compliance owner | Not started |
| Penetration test / red-team exercise | Security owner | Not started |
