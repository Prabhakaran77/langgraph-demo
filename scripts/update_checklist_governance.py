"""Second-pass checklist status update: governance, architecture, UI, demo, final.

Handles both six-column and five-column tables by treating the final cell as the
acceptance evidence. Statuses are honest: owner-only, blocked, or partial items
stay partial or blocked.
"""

from __future__ import annotations

import re
from pathlib import Path

path = Path("REQUIREMENTS_CHECKLIST.md")
lines = path.read_text(encoding="utf-8").splitlines()

UPDATES = {
    # Governance: the owner authorized autonomous M5-M13 work.
    "GOV-12": ("~", "Owner authorized autonomous implementation in the 2026-12-13 request; gate signatures still pending"),
    "GOV-13": ("x", "CONCEPTS.md cards + docs/PLATFORM_MODULES.md per module"),
    "GOV-14": ("x", "ADR-010..ADR-014 and decision notes"),
    "GOV-15": ("~", "Changes remain uncommitted for owner inspection"),
    "GOV-16": ("x", "Reproducible commands in EXPERIMENTS.md and docs/EVALUATION_AND_PERFORMANCE.md"),
    "GOV-17": ("x", "DEBUGGING.md runbooks + failure taxonomy"),
    "GOV-18": ("x", "graph / rag / platform / web module boundaries"),
    "GOV-19": ("x", "Additive platform layer; existing graph and tests preserved"),
    "GOV-20": ("x", "Full regression suite green after each module"),
    "GOV-21": ("x", "ADR-012 additive migration plan; docs/DEPLOYMENT.md rollback"),
    "GOV-22": ("x", "Coverage matrix in REQUIREMENTS_CHECKLIST.md; deferrals recorded"),
    "GOV-23": ("~", "Concept cards and experiments exist; owner practice pending"),
    "GOV-24": ("x", "PROGRESS.md document health table maintained"),
    "GOV-25": ("x", "PROGRESS.md per-module completion records"),
    "GOV-26": ("x", "VPN domain across agent, RAG, tools, evals, UI"),
    "GOV-27": ("x", "P0-3 public projection + no secrets in frontend bundle"),
    "GOV-28": ("x", "Structured backend telemetry; UI receives safe events only"),
    "GOV-29": ("x", "2026-12-13 change log in PROGRESS.md"),
    "GOV-30": ("~", "Owner gate sign-off remains required"),
    # Audit / resources owned by the learner.
    "AUD-16": ("~", "Blocked: no LangSmith key/project"),
    "RES-03": ("~", "CONCEPTS.md agentic cards; course notes incomplete"),
    "RES-04": ("~", "Framework matrix + parity lab; Academy notes incomplete"),
    "RES-05": ("~", "CONCEPTS.md RAG/agent cards; course notes incomplete"),
    "RES-06": ("~", "Advanced RAG technique tables"),
    "RES-07": ("~", "Agentic router + docs/PLATFORM_MODULES.md"),
    "RES-08": ("x", "Seven-framework matrix in experiments/frameworks/README.md"),
    "RES-09": ("~", "Verified-link table; periodic re-check pending"),
    "RES-10": ("~", "Paper-linked concept cards; full notes pending"),
    "RES-11": ("~", "Last link check 2026-12-11; re-check pending"),
    "RES-12": ("x", "Evidence-only rule; no invented URLs or benchmarks"),
    # Architecture.
    "ARC-01": ("x", "pyproject.toml + Python 3.12"),
    "ARC-02": ("x", "support_agent/web.py FastAPI app"),
    "ARC-03": ("x", "Compiled LangGraph agent remains answer path"),
    "ARC-04": ("x", "ProviderRegistry + Gemini/Bedrock/Azure/Vertex adapters"),
    "ARC-05": ("~", "Embedding backends exist; comparative benchmark blocked"),
    "ARC-07": ("~", "In-memory KnowledgeGraph; Neo4j deployment deferred"),
    "ARC-08": ("~", "In-process cache/session store; Redis deferred until measured need"),
    "ARC-09": ("x", "React + TypeScript frontend with lint/build/tests"),
    "ARC-10": ("~", "Local evaluation/telemetry; LangSmith blocked"),
    "ARC-11": ("x", "Dockerfile, frontend/Dockerfile, compose.yaml"),
    "ARC-12": ("~", "Cloud Run runbook only; not deployed"),
    "ARC-13": ("x", ".github/workflows/ci.yml"),
    "ARC-14": ("x", "Dependencies added per milestone only"),
    "ARC-15": ("x", "ADR before platform/dependency adoption"),
    "ARC-16": ("x", "Modular monolith; no service split"),
    "ARC-17": ("x", "Provider, retriever, reranker, tool, audit/store interfaces"),
    "ARC-18": ("x", "FAISS fallback, optional platform composition, rollback runbook"),
    "ARC-19": ("x", "VPN scenarios across all modules"),
    "ARC-20": ("x", "ADR-001..ADR-014"),
    # Use cases.
    "USE-04": ("~", "Multi-step graph + agentic router; scenario suite partial"),
    "USE-05": ("x", "decompose_query + AgenticRagRouter tests"),
    "USE-06": ("x", "Deterministic retrieval router + tests"),
    "USE-07": ("x", "Ticket tools + approval/audit tests"),
    "USE-08": ("~", "Approval queue + exact-match registry; chat interrupt/resume missing"),
    "USE-09": ("~", "Session + scoped memory; durable graph checkpointer missing"),
    "USE-10": ("x", "Evaluation report + CI gate"),
    "USE-11": ("~", "Structured traces locally; LangSmith blocked"),
    "USE-12": ("~", "Console + citations implemented; recorded seven-scenario demo pending"),
    # Learning cycle.
    "LRN-01": ("~", "Per-topic records partial"),
    "LRN-02": ("~", "Concept cards + docs; 12-question completeness pending"),
    "LRN-03": ("x", "CONCEPTS.md cards explain what/why"),
    "LRN-04": ("x", "CONCEPTS.md components/data flow"),
    "LRN-05": ("x", "Use cases/alternatives in concept cards"),
    "LRN-06": ("x", "Trade-offs in concept cards"),
    "LRN-07": ("x", "NEXUS implementation links"),
    "LRN-08": ("x", "Testing/evaluation sections"),
    "LRN-09": ("x", "DEBUGGING.md failure modes"),
    "LRN-10": ("~", "Experiment learnings recorded; further runs blocked"),
    "LRN-11": ("x", "Advanced RAG, providers, frameworks compared"),
    "LRN-12": ("x", "Frozen fixtures and metrics for comparisons"),
    # Milestone/gate items that remain genuinely open or blocked.
    "M0-01": ("~", "Blocked: owner key rotation outstanding; secret scan clean"),
    "M0-13": ("~", "Conditional sign-off; blocked on key rotation"),
    "M1-09": ("~", "Questions ready; owner practice pending"),
    "M1-10": ("~", "Owner deferred G1 pending evidence review"),
    "M2-08": ("~", "Owner deferred G2 pending evidence review"),
    "M4-11": ("~", "Owner review pending"),
    "G4-P0-4+": ("~", "Not performed; owner approval required"),
    "AGT-01": ("x", "Deterministic graph + bounded orchestrator decision matrix"),
    "SEC-12": ("~", "Blocked: owner key rotation; secret scan clean"),
    "UI-22": ("~", "Access fingerprint isolation tested; multi-tab UI test pending"),
    "UI-34": ("~", "English-only; i18n out of scope"),
    "UI-36": ("~", "Deferred by decision; no upload UX"),
    "UI-37": ("~", "Not implemented; recorded as out of scope"),
    "UI-38": ("~", "Deferred by decision; no export"),
    "UI-39": ("~", "NEXUS naming consistent; design review pending"),
    "UI-40": ("~", "Console/demo runnable; live credentialed demo pending"),
    # Demo.
    "DEMO-01": ("x", "VPN scenarios in demo script and tests"),
    "DEMO-02": ("x", "Planner/executor activity trace"),
    "DEMO-03": ("x", "Citations in API and UI"),
    "DEMO-04": ("x", "KB tool grounded answers with citations"),
    "DEMO-05": ("x", "Ticket read/create tools with audit"),
    "DEMO-06": ("x", "VPN account tools with approval"),
    "DEMO-07": ("~", "Approval queue implemented; chat resume pending"),
    "DEMO-08": ("x", "Error paths return user-safe messages"),
    "DEMO-09": ("x", "Automated UI/API tests cover the flow"),
    "DEMO-10": ("~", "Live credentialed walkthrough pending"),
    # Final outcomes.
    "FIN-01": ("~", "Design review + demo pending owner"),
    "FIN-02": ("x", "Framework matrix + runnable LangGraph baseline"),
    "FIN-03": ("x", "Traditional/advanced/agentic RAG implemented"),
    "FIN-04": ("x", "Tools + MCP + multi-agent orchestration implemented"),
    "FIN-05": ("~", "Local eval/trace/debug complete; LangSmith blocked"),
    "FIN-06": ("x", "M10 offline benchmark + cost ledger"),
    "FIN-07": ("~", "Packaging/security complete; live deployment blocked"),
    "FIN-08": ("~", "Interview bank ready; walkthrough pending"),
    "FIN-09": ("~", "Console/demo ready; stakeholder demo pending"),
    "FIN-10": ("~", "Open items are documented deferrals/blockers"),
}

row_re = re.compile(r"^\| \[[ x~!]\] \| ([A-Za-z0-9+-]+) \|")
updated = 0
missing: list[str] = []
for index, line in enumerate(lines):
    match = row_re.match(line)
    if not match:
        continue
    item = match.group(1)
    if item not in UPDATES:
        continue
    mark, evidence = UPDATES[item]
    cells = line.split("|")
    if len(cells) < 6:
        missing.append(item)
        continue
    cells[1] = f" [{mark}] "
    cells[-2] = f" {evidence} "
    lines[index] = "|".join(cells)
    updated += 1

path.write_text("\n".join(lines) + "\n", encoding="utf-8")
print(f"updated={updated} missing={missing}")
