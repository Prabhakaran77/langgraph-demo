# M2 — Framework Parity Lab

- **Contract version:** `m2-v1`
- **Date:** 2026-12-11
- **Status:** complete for the three runnable frameworks; seven-framework matrix recorded
- **Report:** `reports/m2_framework_parity_2026-12-11.json`

## 1. What this measures

The lab freezes one small VPN-support task and runs it in multiple orchestration
frameworks. It deliberately uses a deterministic retriever and router so the
comparison isolates **orchestration, state, tools, events, and packaging** from
model quality. Model quality is measured separately in E-01 and M9.

It does **not** claim that one framework produces better answers. It answers:
which framework best expresses NEXUS's required graph, tool, approval, streaming,
state, and observability contracts with acceptable operational cost?

## 2. Common task contract

Input fixtures (`task_contract.py`):

| Case | Message | Required `next_action` | Required citation |
| --- | --- | --- | --- |
| `disconnect-with-name` | My VPN keeps disconnecting. My name is Alice Johnson. | `request_approval` | `vpn-guide.md#disconnects` |
| `missing-name` | My VPN keeps disconnecting. | `ask_employee_name` | `vpn-guide.md#disconnects` |
| `install-windows` | How do I install the VPN on Windows? | `answer` | `vpn-guide.md#install-windows` |

Every implementation must return:

```json
{
  "case_id": "...",
  "answer": "...",
  "citations": [{"source": "...", "title": "...", "snippet": "..."}],
  "next_action": "answer | ask_employee_name | request_approval",
  "requires_approval": true,
  "events": ["retrieve", "route:...", "...", "finalize"]
}
```

Behavioral requirements:

1. retrieve one supporting KB passage with a source citation;
2. recognize when a ticket is appropriate;
3. require approval before the sensitive action;
4. return a typed structured result;
5. expose an activity event list.

## 3. Runnable implementations

| Framework | Version | Status | Runtime (3 cases) | LOC | Install footprint |
| --- | --- | --- | --- | --- | --- |
| LangGraph | `langgraph==1.2.9` | 3/3 passed | 3.09 ms | 120 | already in baseline |
| Pydantic AI | `pydantic-ai-slim==2.80.0` | 3/3 passed | 23.29 ms | 112 | 37 MB |
| LlamaIndex Workflows | `llama-index-core==0.14.26` | 3/3 passed | 12.27 ms | 164 | 136 MB |

Runtime is measured after imports, over three cases, on the same machine. It is
workflow overhead, not model latency. LOC counts non-blank, non-comment lines in
each implementation file and excludes the shared contract.

### Reproduce

```bash
# LangGraph only
.venv/bin/python experiments/frameworks/run_parity.py

# Isolated optional frameworks
uv venv /tmp/nexus-frameworks/pydantic --python 3.12
uv pip install --python /tmp/nexus-frameworks/pydantic/bin/python \
  pydantic-ai-slim==2.80.0 pydantic==2.12.5

uv venv /tmp/nexus-frameworks/llama --python 3.12
uv pip install --python /tmp/nexus-frameworks/llama/bin/python \
  llama-index-core==0.14.26

.venv/bin/python experiments/frameworks/run_parity.py \
  --external pydantic_ai=/tmp/nexus-frameworks/pydantic/bin/python \
  --external llama_index=/tmp/nexus-frameworks/llama/bin/python \
  --json-out reports/m2_framework_parity_2026-12-11.json
```

## 4. Seven-framework matrix

Scores are 0–5 and weighted by the criteria in `LEARNING_ROADMAP.md` §7.2. They
are evidence-based judgements from the official documentation reviewed on
2026-12-11 plus the smoke tests below — not popularity scores.

| Criterion (weight) | LangGraph | Pydantic AI | LlamaIndex | CrewAI | Google ADK | OpenAI Agents | MS Agent Framework |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Architecture clarity (15%) | 5 | 4 | 4 | 3 | 4 | 4 | 4 |
| State/memory (15%) | 5 | 4 | 4 | 3 | 4 | 4 | 4 |
| Tool integration (15%) | 5 | 5 | 5 | 5 | 5 | 5 | 5 |
| HITL/approvals (10%) | 5 | 4 | 4 | 3 | 4 | 4 | 4 |
| Streaming/activity (10%) | 5 | 5 | 5 | 3 | 5 | 5 | 4 |
| Evaluation/tracing (10%) | 5 | 4 | 4 | 3 | 4 | 4 | 4 |
| Deployment/operations (10%) | 4 | 3 | 4 | 3 | 4 | 3 | 3 |
| Documentation/maturity (10%) | 5 | 4 | 4 | 4 | 4 | 4 | 3 |
| Developer experience (5%) | 4 | 5 | 4 | 4 | 4 | 5 | 4 |
| **Weighted score** | **4.85** | **4.20** | **4.25** | **3.45** | **4.25** | **4.20** | **3.95** |
| **Task-runnable here** | yes | yes | yes | no | no | no | no |
| **Install + import smoke** | yes | yes | yes | yes | yes | yes | yes |

## 5. Evidence notes

### LangGraph

- Explicit `StateGraph`, typed state, conditional edges, and a compiled graph.
- Production baseline already uses planner → executor → tools → evaluator →
  correction → finalize with bounded loops.
- Checkpointing/interrupts are documented for durable HITL, which is an M7
  requirement.
- Cost: more concepts and boilerplate than a single-agent SDK.
- Source: <https://langchain-ai.github.io/langgraph/>.

### Pydantic AI

- Strong typed DX: `Agent`, `RunContext`, Pydantic output types, dependency
  injection, and `pydantic-graph` underneath.
- The parity implementation used a deterministic `FunctionModel` and a typed
  `TaskResult`; tools and final structured output were validated by Pydantic.
- Durable execution is an optional capability; deployment is a library concern.
- Source: <https://ai.pydantic.dev/agents/>.

### LlamaIndex Workflows

- Event-and-step model maps naturally to the shared activity contract. The
  parity implementation used `StartEvent`, custom events, `StopEvent`, and a
  `FunctionTool`.
- Workflows support streaming, state, human-in-the-loop events, and durable
  execution.
- Larger install footprint and a second abstraction layer if NEXUS keeps
  LangChain/LangGraph.
- Source: <https://developers.llamaindex.ai/python/llamaagents/workflows/>.

### CrewAI

- Role/goal/backstory agents and crews are fast to prototype; Flows add explicit
  orchestration and HITL.
- Installed and imported successfully (`crewai==1.15.51`), but not task-runnable
  in this experiment. The 568 MB install footprint and its agent-centric
  abstractions fit team-style delegation better than a strict typed workflow.
- Source: <https://docs.crewai.com/en/concepts/agents>.

### Google ADK

- Agent plus graph-workflow model, strong Gemini/Google Cloud integration,
  streaming/live support, evaluation, and deployment story.
- Installed and imported successfully (`google-adk==2.16.1`), but not
  task-runnable here. Vendor gravity toward Google Cloud is the main trade-off.
- Source: <https://google.github.io/adk-docs/>.

### OpenAI Agents SDK

- Small primitive set: agents, handoffs, guardrails, sessions, MCP tools,
  tracing, and human-in-the-loop interruptions.
- Installed and imported successfully (`openai-agents==0.27.0`), but not
  task-runnable here. The built-in tracing/eval story is strong; deployment is a
  library/Responses API concern.
- Source: <https://openai.github.io/openai-agents-python/>.

### Microsoft Agent Framework

- Successor to Semantic Kernel/AutoGen with agents, sessions, middleware,
  telemetry, MCP, and graph-based workflows.
- Installed and imported successfully (`agent-framework==1.27.0`), but not
  task-runnable here. Largest footprint (742 MB), Azure/Foundry gravity, and
  newer documentation reduce near-term fit.
- Source: <https://learn.microsoft.com/en-us/agent-framework/overview/>.

## 6. Setup smoke tests

All seven installed and imported in isolated Python 3.12 environments:

| Framework | Pinned version | Install time (warm uv cache) | Site-packages |
| --- | --- | ---: | ---: |
| LangGraph | `1.2.9` | baseline | baseline |
| Pydantic AI | `2.80.0` | 1.0 s | 37 MB |
| LlamaIndex | `0.14.26` | 1.7 s | 136 MB |
| OpenAI Agents | `0.27.0` | 4.1 s | 64 MB |
| Google ADK | `2.16.1` | 1.2 s | 68 MB |
| CrewAI | `1.15.51` | 13.9 s | 568 MB |
| MS Agent Framework | `1.27.0` | 13.2 s | 742 MB |

**Caveat:** these are warm-cache installs on one machine, not cold-start
benchmarks. The footprint and dependency surface are the more durable signals.

## 7. Decision

Stay on LangGraph for the production agent. It has the highest weighted score,
already implements the required graph, and gives the most direct path to durable
state and HITL in M7. Pydantic AI is the strongest alternative for typed,
single-agent workflows; LlamaIndex is the strongest alternative for
event-driven, retrieval-centric workflows.

No rewrite is approved. Revisit only if M4–M7 evidence shows a concrete blocker
that LangGraph cannot solve, and record a new ADR before changing course.
