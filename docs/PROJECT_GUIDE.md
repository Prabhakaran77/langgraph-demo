# Project Guide: LangGraph VPN Support Agent

**Repository:** `/Users/pvks/PycharmProjects/langgraph-demo`  
**Documented commit:** `11f7b7e0` (`docs`, branch `docs`, tracking `origin/docs`); parent `91ffc9e1` (`commit`), grandparent `65667311` (`Initial commit`). The guide describes this commit plus the current uncommitted corrections to this document.  
**Inspection date:** 2026-10-28  
**Runtime used for verification:** Python 3.12.15 in `.venv`  
**Primary entry point:** `tech_support_agent.py`  
**Document status:** Verified against the working tree at `11f7b7e0` plus the current corrections to this guide. No application logic, dependency pins, database schema, or tracked source/artifact content was intentionally changed while producing this guide. The guide itself is tracked at `11f7b7e0`; this revision contains the verification corrections.

> **Secret-handling note:** This guide intentionally contains **no API key values**. It references environment-variable names and file paths only. The repository tracks `.env` in Git and has a configured `origin`; treat both keys as potentially exposed. See [Security](#16-security) before any further sharing or pushing.

---

## Table of Contents

1. [How to Read This Guide](#1-how-to-read-this-guide)
2. [Executive Summary](#2-executive-summary)
3. [Repository Inventory](#3-repository-inventory)
4. [Architecture](#4-architecture)
5. [End-to-End Execution Flow](#5-end-to-end-execution-flow)
6. [`tech_support_agent.py` Deep Dive](#6-tech_support_agentpy-deep-dive)
7. [`build_knowledge_base.py` Deep Dive](#7-build_knowledge_basepy-deep-dive)
8. [`init_db.py` Deep Dive](#8-init_dbpy-deep-dive)
9. [Data Model and Persistence](#9-data-model-and-persistence)
10. [LangGraph Internals](#10-langgraph-internals)
11. [LLM Integration](#11-llm-integration)
12. [Tool and API Reference](#12-tool-and-api-reference)
13. [Configuration Reference](#13-configuration-reference)
14. [Setup and Execution](#14-setup-and-execution)
15. [Debugging and Observability](#15-debugging-and-observability)
16. [Security](#16-security)
17. [Testing Strategy and Verification](#17-testing-strategy-and-verification)
18. [Limitations and Known Issues](#18-limitations-and-known-issues)
19. [Extension Points and Roadmap](#19-extension-points-and-roadmap)
20. [Appendices](#20-appendices)

---

## 1. How to Read This Guide

This is a codebase-specific guide, not a LangGraph tutorial. Every claim is tied to a file, line range, command, or runtime observation.

### Verification legend

| Marker | Meaning |
|---|---|
| ✅ **Verified** | Confirmed by executing code or inspecting live runtime state during documentation. |
| 📄 **Static** | Confirmed by reading the current source, configuration, or generated artifact. |
| 🔮 **Inferred** | A design rationale or likely behavior that follows from the code but was not directly exercised. |
| ❌ **Not implemented** | Explicitly absent from the repository. |
| ⚠️ **Risk / limitation** | A behavior or repository state that can cause incorrect results, security exposure, or operational trouble. |

### What was actually inspected and executed

- Full source read of `tech_support_agent.py`, `build_knowledge_base.py`, `init_db.py`, `requirements.txt`, `pyproject.toml`, `main.py`, `.gitattributes`.
- Runtime introspection of the compiled graph, state schema, tool schemas, FAISS index, and LLM object.
- End-to-end conversation with the real Gemini free-tier API: four turns covering RAG, ticket creation, VPN reactivation, and ticket closure.
- Direct invocation of every SQLite tool against a temporary copy of the database, covering success and error paths.
- SQLite schema and row inspection.
- Git history, tracked-file inventory, working-tree status, file permissions, and line-ending inspection.
- PDF metadata and text extraction.

### What was not done

- No automated test suite exists to run; testing was manual and scripted.
- Ticket-ID collision, concurrent writers, and provider outages were not exercised.
- Off-topic refusal was not tested repeatedly enough to make a statistical claim; it is prompt-driven behavior.
- Third-party library internals are cited only where they determine project behavior (reducers, tool routing, tool error handling).
- All 10 Mermaid diagrams were rendered successfully with Mermaid CLI 12.0.0 (using the locally installed Chrome) in a temporary directory outside the repository. No Mermaid renderer is installed in the repository itself. See [Appendix D](#appendix-d-mermaid-verification).

---

## 2. Executive Summary

### 2.1 What this service is

A local, synchronous command-line IT-support agent for Acme Corp VPN issues. It combines:

1. **Retrieval-augmented generation (RAG)** over a 28-page Forcepoint VPN client guide using FAISS and Gemini embeddings.
2. **Tool calling** for support-ticket creation/update and VPN user lookup/reactivation/provisioning.
3. **A single-agent ReAct loop** implemented as a two-node LangGraph graph: `chatbot` and `tools`.
4. **SQLite persistence** for tickets and VPN access state.
5. **A CLI chat loop** that maintains conversation history only in process memory.

### 2.2 What this service is not

| Capability | Status |
|---|---|
| HTTP/REST API | ❌ Not implemented |
| Authentication / authorization | ❌ Not implemented |
| Multi-user sessions | ❌ Not implemented |
| LangGraph checkpointer / durable conversation state | ❌ Not implemented |
| Streaming responses | ❌ Not implemented |
| Human-in-the-loop approvals | ❌ Not implemented |
| Automated tests / CI | ❌ Not implemented |
| Structured logging / tracing / metrics | ❌ Not implemented |
| Database migrations | ❌ Not implemented |
| Docker / deployment manifests | ❌ Not implemented |

### 2.3 Verified project facts

| Fact | Value | Evidence |
|---|---|---|
| Runtime entry point | `tech_support_agent.py` | `if __name__ == "__main__"` at `tech_support_agent.py:268` |
| Graph nodes | `chatbot`, `tools` | `tech_support_agent.py:261-262`; runtime graph introspection |
| Graph edges | `START → chatbot`, `chatbot → tools` (conditional), `chatbot → END` (conditional), `tools → chatbot` | `tech_support_agent.py:263-265`; `draw_mermaid()` |
| State schema | `MessagesState` with one `messages` key | `tech_support_agent.py:194`, `260` |
| Tools | 5 | `tech_support_agent.py:190` |
| LLM | `gemini-3.6-flash`, native Google integration, `thinking_level="minimal"` | `tech_support_agent.py:19-23` |
| Embeddings | `gemini-embedding-2`, 3072 dimensions | `tech_support_agent.py:30-36`; runtime index inspection |
| Vector index | FAISS `IndexFlatL2`, 59 vectors, 59 docstore entries | `faiss_index/`; runtime introspection |
| PDF corpus | 28 pages, 40,291 extracted characters | `vpn_user_guide.pdf`; `pypdf` extraction |
| Chunking | 1,000 characters, 200 overlap → 59 chunks | `build_knowledge_base.py:19`; build output |
| SQLite tables | `tickets`, `vpn_user_access` | `init_db.py:13-28`; live DB schema |
| Conversation persistence | In-memory only | `tech_support_agent.py:270-277`; no checkpointer |
| Default LangGraph recursion limit | 10,007 in installed `langgraph==1.2.9` | `.venv/lib/python3.12/site-packages/langgraph/_internal/_config.py:32` |
| Python | 3.12.15 | `.venv` |
| Tracked files | 16,462 total; 16,441 under `.venv/` | `git ls-files` |
| Git remote | `origin` configured; branch `docs` tracks `origin/docs` at `11f7b7e0` | `git remote -v`, `git status -sb` |

### 2.4 Provider and cost model

The implementation is configured for Google Gemini's free tier:

- Chat: native `ChatGoogleGenerativeAI` with `gemini-3.6-flash`.
- Embeddings: `OpenAIEmbeddings` class pointed at Gemini's OpenAI-compatible endpoint with `gemini-embedding-2`.
- API key: `GEMINI_API_KEY` from `.env`.
- No paid OpenAI service is used by the current code. `OPENAI_API_KEY` is present in `.env` but unused.

Free-tier quotas, model availability, and data-use policies are provider-side concerns and can change independently of this repository. The code contains no quota handling or fallback model.

---

## 3. Repository Inventory

### 3.1 Source and configuration files

| Path | Lines / size | Role | Git status | Notes |
|---|---:|---|---|---|
| `tech_support_agent.py` | 278 lines | Main application: LLM, RAG, tools, graph, CLI | Tracked; clean at `11f7b7e0` | CRLF line endings |
| `build_knowledge_base.py` | 37 lines | One-off PDF → chunk → embed → FAISS index builder | Tracked | Run before first agent start |
| `init_db.py` | 51 lines | One-off SQLite schema and seed bootstrap | Tracked | Does **not** reset existing data despite docstring |
| `main.py` | 0 bytes | Empty placeholder | Tracked | Not an entry point |
| `requirements.txt` | 9 lines | Exact dependency pins | Tracked; clean at `11f7b7e0` | Actual install source |
| `pyproject.toml` | 5 lines | Project metadata only | Tracked | `dependencies = []`; not used for install |
| `.env` | 2 variables | Secret configuration | **Tracked** | Contains `GEMINI_API_KEY` and `OPENAI_API_KEY`; values not reproduced here |
| `.gitattributes` | 2 lines | LF normalization | Tracked | `* text=auto` |
| `vpn_user_guide.pdf` | 395 KB | RAG corpus | Tracked | Forcepoint VPN Client 6.8+ for Windows, Revision B |
| `faiss_index/index.faiss` | 708 KB | FAISS vector data | Tracked | 59 vectors × 3072 dimensions |
| `faiss_index/index.pkl` | 54 KB | FAISS docstore / index metadata | Tracked | Pickle; loaded with dangerous-deserialization flag |
| `support_demo.db` | 20 KB | SQLite database | Tracked; clean at `11f7b7e0` | Contains verification test data |

### 3.2 IDE and generated files

| Path | Status | Notes |
|---|---|---|
| `.idea/` | 5 tracked files | PyCharm project metadata; `workspace.xml` is ignored by `.idea/.gitignore` |
| `__pycache__/` | 3 tracked `.pyc` files | Python bytecode; clean at `11f7b7e0` |
| `.venv/` | 16,441 tracked files | Virtual environment committed to Git — ⚠️ repository hygiene issue |
| `docs/` | 1 tracked file | `docs/PROJECT_GUIDE.md`; created for this document; current corrections uncommitted |

### 3.3 Absent project infrastructure

Verified absent:

- `tests/`, `test_*.py`, `pytest.ini`, `tox.ini`
- `Makefile`, `Dockerfile`, CI workflow files (`.github/workflows`, `.gitlab-ci.yml`)
- Root `.gitignore`
- Database migration framework
- Logging/tracing configuration
- API server or client SDK

### 3.4 Git state

| Item | Value |
|---|---|
| Branch | `docs` |
| HEAD | `11f7b7e0 docs` (parent `91ffc9e1 commit`; grandparent `65667311 Initial commit`) |
| Remotes | `origin`; `docs` tracks `origin/docs` at `11f7b7e0`; `main` tracks `origin/main` at `91ffc9e1` |
| Tracked files | 16,462 |
| Non-`.venv` tracked files | 21 |
| `.venv` tracked files | 16,441 |
| `.env` tracked | Yes, in HEAD and all prior commits |
| `support_demo.db` tracked | Yes |
| `faiss_index/*` tracked | Yes |
| Root `.gitignore` | None |
| Working tree modifications | Modified `docs/PROJECT_GUIDE.md` |

⚠️ **Critical repository-state finding:** `.env` is tracked in `65667311`, `91ffc9e1`, and `11f7b7e0`, and it contains entries for `GEMINI_API_KEY` and `OPENAI_API_KEY`. A remote `origin` is configured; both `docs` and `main` track remote branches at commits containing the tracked `.env`. Treat both keys as potentially exposed and rotate/revoke them; see [Section 16](#16-security). Do not push further until the tracked secret is removed and history is cleaned.

### 3.5 Packaging inconsistency

`pyproject.toml` declares:

```toml
[project]
name = "langgraph-demo"
version = "0.1.0"
requires-python = ">=3.9"
dependencies = []
```

The actual dependency pins live in `requirements.txt`. The declared Python floor is also inconsistent with the installed packages: `langgraph`, `langchain`, `langchain-core`, `langchain-openai`, `langchain-google-genai`, `langchain-community`, `faiss-cpu`, and `python-dotenv` all require Python `>=3.10` in the versions pinned here. The verified environment uses Python 3.12.15.

---

## 4. Architecture

### 4.1 Context diagram

```mermaid
flowchart LR
    U["User"] --> CLI["CLI loop<br/>tech_support_agent.py:268-278"]
    CLI --> G["Compiled LangGraph<br/>MessagesState"]
    G --> C["chatbot node<br/>tech_support_agent.py:250-253"]
    C --> L["Gemini 3.6 Flash<br/>native Google SDK"]
    G --> T["ToolNode<br/>tech_support_agent.py:262"]
    T --> R["search_vpn_knowledge_base<br/>retriever tool"]
    R --> V[("FAISS index<br/>59 vectors x 3072 dims")]
    T --> S[("SQLite<br/>support_demo.db")]
    P["vpn_user_guide.pdf<br/>28 pages"] --> B["build_knowledge_base.py"]
    B --> E["Gemini embeddings<br/>gemini-embedding-2"]
    E --> V
    I["init_db.py"] --> S
```

### 4.2 Component responsibilities

| Component | Responsibility | Implementation |
|---|---|---|
| CLI loop | Read user input, maintain conversation list, invoke graph, print final text | `tech_support_agent.py:268-278` |
| LangGraph state | Hold the message history for one invocation | `MessagesState`, `tech_support_agent.py:194`, `260` |
| `chatbot` node | Prepend system prompt, call Gemini with tools, return one AI message | `tech_support_agent.py:250-253` |
| `tools` node | Execute tool calls emitted by the model, return `ToolMessage`s | `ToolNode(tools=tools)`, `tech_support_agent.py:262` |
| Conditional router | Route to tools if the last AI message contains tool calls; otherwise end | `tools_condition`, `tech_support_agent.py:264` |
| RAG tool | Similarity search over the FAISS index and return concatenated page content | `tech_support_agent.py:37-49` |
| SQLite tools | Create/update tickets, check/reactivate/provision VPN users | `tech_support_agent.py:58-186` |
| Index builder | Load PDF, split text, embed chunks, save FAISS index | `build_knowledge_base.py` |
| DB bootstrap | Create tables and seed demo VPN users | `init_db.py` |

### 4.3 Module dependency diagram

```mermaid
flowchart TD
    A["tech_support_agent.py"] --> D1["python-dotenv"]
    A --> D2["langchain-google-genai"]
    A --> D3["langchain-openai"]
    A --> D4["langchain-community"]
    A --> D5["langchain-core"]
    A --> D6["langgraph"]
    A --> D7["sqlite3 (stdlib)"]
    A --> F1["faiss_index/index.faiss"]
    A --> F2["faiss_index/index.pkl"]
    A --> F3["support_demo.db"]
    A --> F4[".env"]

    B["build_knowledge_base.py"] --> D1
    B --> D8["pypdf / PyPDFLoader"]
    B --> D9["langchain-text-splitters"]
    B --> D3
    B --> D4
    B --> F5["vpn_user_guide.pdf"]
    B --> F1
    B --> F2

    I["init_db.py"] --> D7
    I --> F3

    M["main.py"] -. "empty" .-> X["No imports"]
```

### 4.4 Runtime topology and trust boundaries

```mermaid
flowchart TB
    subgraph Local["Local machine"]
        CLI["CLI process"]
        FS["Project files<br/>PDF, FAISS, SQLite, .env"]
        VENV[".venv dependencies"]
        CLI --> FS
        CLI --> VENV
    end

    subgraph Google["Google Gemini API"]
        CHAT["Chat completions<br/>native SDK"]
        EMB["Embeddings<br/>OpenAI-compatible endpoint"]
    end

    CLI -->|"HTTPS + GEMINI_API_KEY"| CHAT
    CLI -->|"HTTPS + GEMINI_API_KEY"| EMB
```

Trust boundaries:

- **User input** is untrusted text sent directly to the LLM.
- **PDF content** is untrusted from the LLM's perspective; it becomes tool output and can contain prompt-injection text.
- **Tool outputs** are trusted by the graph and fed back to the LLM without sanitization.
- **SQLite and FAISS artifacts** are local files trusted at load time. FAISS uses pickle deserialization.
- **Gemini** is an external service; prompts, tool results, and retrieved document text leave the machine.
- There is no authentication boundary between the CLI user and the tools; anyone who can run the process can mutate the database.

### 4.5 Key design decisions and trade-offs

| Decision | Rationale | Trade-off |
|---|---|---|
| Single `chatbot` node + `ToolNode` instead of a multi-agent graph | Minimal ReAct loop; easy to inspect and demo | No specialization, planning, or separation of concerns |
| Native `ChatGoogleGenerativeAI` for chat | Gemini 3 thought signatures are preserved across tool calls | Provider-specific integration; less portable than OpenAI-compatible API |
| `OpenAIEmbeddings` pointed at Gemini's OpenAI-compatible endpoint | Reuses the existing LangChain embedding class and FAISS integration | Class name is misleading; Gemini-specific parameters must be set manually |
| FAISS on local disk | Zero infrastructure, fast local similarity search | Static index, no metadata filtering, pickle risk, rebuild required when corpus changes |
| SQLite on local disk | Zero infrastructure, transactional, easy to inspect | Single-machine, limited concurrency, no migrations |
| Prompt-driven workflow policy | Fast to iterate; no custom orchestration code | Policy is probabilistic and can be bypassed by model behavior or prompt injection |
| Manual conversation list in CLI | No checkpointer dependency | No durable sessions, no `thread_id`, no resume, no multi-user support |
| Synchronous `invoke` | Simple control flow | No streaming, no cancellation, no async concurrency |

---

## 5. End-to-End Execution Flow

### 5.1 Import-time startup flow

Importing `tech_support_agent` executes substantial top-level work before any chat begins.

```mermaid
flowchart TD
    S["Python starts"] --> E["load_dotenv(override=True)<br/>tech_support_agent.py:3"]
    E --> P["Resolve DB_PATH<br/>tech_support_agent.py:7"]
    P --> K["Read GEMINI_API_KEY<br/>tech_support_agent.py:12"]
    K --> L["Construct ChatGoogleGenerativeAI<br/>tech_support_agent.py:19-23"]
    L --> EM["Construct OpenAIEmbeddings<br/>tech_support_agent.py:30-36"]
    EM --> F["FAISS.load_local('faiss_index')<br/>tech_support_agent.py:37-39"]
    F --> R["Create retriever (k=4)<br/>tech_support_agent.py:40"]
    R --> RT["Create retriever tool<br/>tech_support_agent.py:42-49"]
    RT --> T["Define SQLite tools<br/>tech_support_agent.py:58-186"]
    T --> B["Bind tools to LLM<br/>tech_support_agent.py:190-191"]
    B --> G["Build and compile graph<br/>tech_support_agent.py:260-266"]
    G --> M{"__main__?"}
    M -->|Yes| CLI["Start CLI loop<br/>tech_support_agent.py:268-278"]
    M -->|No| DONE["Module import complete"]
```

Important consequences:

- **FAISS is loaded at import time.** If `faiss_index/` is missing or corrupt, the process fails before the CLI starts. This was observed directly: `RuntimeError: ... could not open faiss_index/index.faiss ... No such file or directory`.
- **The database is not opened at import time.** `support_demo.db` is only touched when a tool runs. A missing DB file will be created empty by `sqlite3.connect`, then queries fail with `no such table`.
- **No network call is guaranteed at import time.** Client objects are constructed, but chat and embedding calls happen later. The embedding client is used by FAISS only when a query is embedded at retrieval time.
- **`load_dotenv(override=True)` makes `.env` authoritative** over pre-existing process environment variables. This is useful for reproducibility but can surprise production deployments where environment variables are expected to win.

### 5.2 Per-turn execution flow

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant CLI as CLI loop
    participant G as LangGraph
    participant C as chatbot node
    participant L as Gemini 3.6 Flash
    participant T as ToolNode
    participant F as FAISS
    participant D as SQLite

    U->>CLI: Enter text
    CLI->>CLI: Append user dict to conversation
    CLI->>G: invoke({"messages": conversation})
    G->>G: add_messages reducer converts/merges
    G->>C: state["messages"]
    C->>L: SystemMessage + full history
    L-->>C: AIMessage (possibly tool_calls)
    C-->>G: {"messages": [AIMessage]}
    alt AIMessage has tool_calls
        G->>T: tools_condition returns "tools"
        alt retriever tool
            T->>F: similarity search top 4
            F-->>T: Document list
            T-->>G: ToolMessage (joined text)
        else SQLite tool
            T->>D: SELECT / INSERT / UPDATE
            D-->>T: result or error
            T-->>G: ToolMessage
        end
        G->>C: state with ToolMessage(s)
        C->>L: SystemMessage + full history + tool result
        L-->>C: final AIMessage
        C-->>G: {"messages": [AIMessage]}
    end
    G-->>CLI: final state
    CLI->>CLI: conversation = result["messages"]
    CLI->>U: print conversation[-1].text
```

### 5.3 Step-by-step request trace

For a single user turn:

1. **Input read.** `input("You: ")` at `tech_support_agent.py:272` blocks until the user presses Enter.
2. **Exit check.** `user_input.lower() in ("quit", "exit")` at line 273. Leading/trailing whitespace is not stripped, so `" quit "` is treated as normal input.
3. **User message appended.** A plain dict `{"role": "user", "content": user_input}` is appended at line 275. After the first turn, `conversation` is a list of LangChain message objects, so this list becomes heterogeneous (messages + dict) until the reducer normalizes it.
4. **Graph invocation.** `agent.invoke({"messages": conversation})` at line 276. No `config`, no `thread_id`, no `checkpointer`.
5. **State normalization.** `MessagesState` uses `add_messages`, which calls `convert_to_messages` on the input list, coercing the dict into a `HumanMessage`, assigning missing IDs, and merging by message ID.
6. **`chatbot` node.** At lines 250-253, a new `SystemMessage` is prepended to `state["messages"]`, then `llm_with_tools.invoke(messages)` is called. The system prompt is not stored in state.
7. **Model decision.** Gemini returns an `AIMessage`. If it contains `tool_calls`, the graph routes to `tools`; otherwise it routes to `END`.
8. **Tool execution.** `ToolNode` executes every tool call in the last `AIMessage`. Each tool returns a string, which becomes a `ToolMessage` with the matching `tool_call_id`.
9. **Loop back.** The `tools → chatbot` edge sends the state back to `chatbot` with the tool result in history. The model sees the tool output and either calls another tool or produces a final answer.
10. **Termination.** When the last `AIMessage` has no `tool_calls`, `tools_condition` returns `"__end__"` and the graph ends.
11. **State replacement.** The CLI replaces `conversation` with `result["messages"]` at line 277. This includes all messages from the turn, including tool calls and tool results.
12. **Output.** `print("Agent:", conversation[-1].text, "\n")` at line 278. `.text` is used because the native Gemini integration returns content blocks rather than a plain string.

### 5.4 State evolution across turns

The following table describes the observed four-turn verification run. Exact model wording varies between runs.

| Turn | User input (summary) | Messages added in the turn | Tool calls | Database effect |
|---:|---|---|---|---|
| 1 | VPN client won't connect; troubleshooting | Human, AI(tool call), Tool, AI(final) | `search_vpn_knowledge_base` | None |
| 2 | "I'm Bob Smith... create a ticket" | Human, AI(tool call), Tool, AI(final) | `create_support_ticket` | Inserted `T-587103`, status `open` |
| 3 | "Yes, check my VPN status" | Human, AI(tool call), Tool, AI(final) | `check_vpn_user` | Bob's status changed `inactive → active`; `was_reactivated=True` |
| 4 | "It's working now" | Human, AI(tool call), Tool, AI(final) | `update_ticket` | Ticket `T-587103` status `closed`; description appended; `updated_at` set |

After four turns, the in-memory history contained the four Human messages, four tool-call AI messages, four Tool messages, and four final AI messages. The system prompt was never stored in the history; it was prepended fresh on every `chatbot` invocation.

### 5.5 Observed tool-call transcript

These are the actual tool arguments and results from the verification run. They demonstrate the intended behavior but are not deterministic; the model may choose different wording or arguments.

| Turn | Tool | Arguments | Tool result |
|---:|---|---|---|
| 1 | `search_vpn_knowledge_base` | `{"query": "troubleshoot VPN client won't connect"}` | Forcepoint guide troubleshooting text, including retry options and random local VPN ports |
| 2 | `create_support_ticket` | `{"employee_name": "Bob Smith", "issue_type": "VPN connection failure", "description": "VPN client won't connect after following knowledge base troubleshooting steps..."}` | `Support ticket T-587103 has been created for Bob Smith. Issue type: VPN connection failure. Status: open.` |
| 3 | `check_vpn_user` | `{"employee_name": "Bob Smith"}` | `employee_name=Bob Smith, status=active, was_reactivated=True, vpn_access=True` |
| 4 | `update_ticket` | `{"ticket_id": "T-587103", "status": "closed", "description": "VPN connection issue resolved after reactivating the user's VPN account."}` | `Ticket T-587103 updated - status: closed, note added.` |

### 5.6 Data mutation summary

| Store | Read/write behavior | Lifetime |
|---|---|---|
| `conversation` list in CLI | Read/write every turn | Process lifetime only |
| LangGraph state | Created per `invoke`; merged by reducer | Single invocation |
| `support_demo.db` | Read/write by SQLite tools | Persistent on disk |
| `faiss_index/` | Read-only at agent runtime | Persistent on disk; rebuilt by script |
| `.env` | Read at import time | Persistent on disk |
| Gemini provider | Chat and embedding calls | External, stateless per request |

---

## 6. `tech_support_agent.py` Deep Dive

File length: **278 lines**. The file is a script, not a package module with a `main()` function; the CLI is guarded by `if __name__ == "__main__"`.

### 6.1 Header, environment, and path configuration (lines 1-12)

```python
import os
from dotenv import load_dotenv
load_dotenv(override=True)

from pathlib import Path

DB_PATH = Path(__file__).resolve().parent / "support_demo.db"

# Free-tier Gemini via its OpenAI-compatible endpoint.
# Get a key (no credit card) at https://aistudio.google.com/apikey
GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
```

What happens:

- `load_dotenv(override=True)` at line 3 loads the nearest `.env` found by `python-dotenv` starting from the calling file's directory (for a normal script run, this script's directory; in REPL/`python -c` contexts, it searches from the current working directory). Because `override=True`, values in `.env` replace existing process environment variables.
- `DB_PATH` at line 7 is resolved relative to the script file, not the current working directory. This makes database access stable regardless of where the process is launched.
- `GEMINI_BASE_URL` at line 11 is the Gemini OpenAI-compatible endpoint. **It is used only by the embeddings client at line 32, not by the chat client.** Chat uses the native Google SDK and its default endpoint.
- `GEMINI_API_KEY` at line 12 is read once at import time. There is no explicit check in this file, but `ChatGoogleGenerativeAI` validates the key in its constructor at lines 19-23. If the key is missing, import fails immediately with a pydantic `ValidationError` (`API key required for Gemini Developer API...`), not at the first request. This was verified by importing the module with the key unset.
- The comment on lines 9-10 is slightly broader than the implementation: it describes the OpenAI-compatible endpoint, but only embeddings use that endpoint.

Design notes:

- Importing `load_dotenv` before other LangChain imports ensures the key is available when client objects are constructed. This ordering matters.
- `override=True` is a deliberate reproducibility choice. In a production service, the usual convention is environment variables override `.env`; this code does the opposite. That is a trade-off, not a bug in the demo context.
- `DB_PATH` being absolute is safer than the relative FAISS path used later. The inconsistency is documented in [Section 18](#18-limitations-and-known-issues).

### 6.2 LLM construction (lines 14-23)

```python
# 1. Create an LLM
# Native Google integration is required: Gemini 3 sends "thought signatures"
# on tool calls, which the OpenAI-compatible layer drops.
from langchain_google_genai import ChatGoogleGenerativeAI

llm = ChatGoogleGenerativeAI(
    model="gemini-3.6-flash",
    api_key=GEMINI_API_KEY,
    thinking_level="minimal",
)
```

What it does:

- Creates a native Google Gemini chat client using `langchain-google-genai==4.4.2`.
- Uses `gemini-3.6-flash`, a free-tier Gemini 3 model at the time of writing.
- Sets `thinking_level="minimal"` to reduce latency. Gemini 3 models perform internal reasoning; minimal thinking produced roughly 1–2 second tool-loop calls in verification, while `gemini-3.8-flash` took roughly 20–200 seconds in the same environment.
- Does **not** set `temperature`. Gemini 3.6 Flash uses fixed sampling defaults; the integration warns that `temperature` would be ignored if supplied.

Why native integration instead of `ChatOpenAI`:

- Gemini 3 attaches a **thought signature** to function-call parts. When the conversation is sent back after a tool result, the signature must be preserved.
- The OpenAI-compatible layer used through `ChatOpenAI` dropped the signature. A real observed failure was:

  ```text
  openai.BadRequestError: Error code: 400
  Function call is missing a thought_signature in functionCall parts.
  ```

- The native integration preserves the signature in the message content blocks and successfully completes multi-step tool loops. This was verified end-to-end.

Trade-offs:

- The code is now coupled to the Google integration package rather than the generic OpenAI-compatible interface.
- Switching to another provider requires changing the LLM class and possibly message handling (`.text` vs `.content`).
- Model names and free-tier availability are provider-side and can change. The model is a hardcoded constant with no fallback.

### 6.3 Embeddings, FAISS, and retriever (lines 25-40)

```python
# 2. Load the knowledge base and create a retriever tool
from langchain_openai import OpenAIEmbeddings
from langchain_community.vectorstores import FAISS
from langchain_core.tools.retriever import create_retriever_tool

embeddings = OpenAIEmbeddings(
    model="gemini-embedding-2",
    base_url=GEMINI_BASE_URL,
    api_key=GEMINI_API_KEY,
    check_embedding_ctx_length=False,
    model_kwargs={"encoding_format": "float"},
)
vectorstore = FAISS.load_local(
    "faiss_index", embeddings, allow_dangerous_deserialization=True
)
retriever = vectorstore.as_retriever(search_kwargs={"k": 4})
```

What it does:

- Uses `OpenAIEmbeddings` as a generic OpenAI-compatible client, pointed at Gemini's endpoint. The class name does not mean OpenAI is being called; the `base_url` and `api_key` are Gemini's.
- `check_embedding_ctx_length=False` makes LangChain send raw text instead of tokenizing it with OpenAI's tokenizer. This is the recommended setting for non-OpenAI OpenAI-compatible providers.
- `model_kwargs={"encoding_format": "float"}` requests float vectors, avoiding base64-encoding compatibility issues.
- `FAISS.load_local("faiss_index", ...)` loads `index.faiss` and `index.pkl` from a path **relative to the current working directory**.
- `allow_dangerous_deserialization=True` is required because `index.pkl` contains a pickled docstore. This permits arbitrary code execution if the index files are attacker-controlled. Only load trusted artifacts.
- `as_retriever(search_kwargs={"k": 4})` creates a retriever that returns the top 4 documents by the index's default similarity metric.

Verified runtime facts:

| Property | Value |
|---|---|
| FAISS index class | `IndexFlatL2` |
| Metric type | L2 (value `1`) |
| Vector count | 59 |
| Vector dimension | 3072 |
| Docstore entries | 59 |
| Top-k | 4 |

Failure modes:

- Missing `faiss_index/` → import-time `RuntimeError` before the CLI starts.
- Corrupt `index.faiss` or `index.pkl` → import-time failure.
- Untrusted `index.pkl` → arbitrary code execution risk.
- Changing the embedding model without rebuilding → dimension mismatch or meaningless similarity results.
- Running from a different working directory → `faiss_index` not found, because this path is relative.

### 6.4 Retriever tool (lines 42-49)

```python
kb_tool = create_retriever_tool(
    retriever,
    name="search_vpn_knowledge_base",
    description=(
        "Search Acme Corp's internal VPN user guide for installation steps, "
        "troubleshooting, and configuration details."
    ),
)
```

What it does:

- Wraps the retriever as a LangChain `StructuredTool`.
- The tool schema has one required string argument, `query` (verified via introspection).
- On invocation, `create_retriever_tool` calls `retriever.invoke(query)`, formats each returned `Document` using its `page_content`, and joins them with `"\n\n"`.
- The tool returns a plain string, not documents or citations. Metadata and source page numbers are not exposed to the model.
- The tool description is what the model sees when deciding whether to call it. It says "Acme Corp's internal VPN user guide", but the actual PDF is a Forcepoint vendor guide (see [Section 7.4](#74-pdf-provenance-and-branding-mismatch)).

Design implications:

- The description strongly biases the model toward retrieval for any VPN setup/troubleshooting question, as intended by the system prompt.
- Because the tool returns raw page text, prompt-injection text inside the PDF becomes part of the model context.
- `k=4` is fixed. There is no score threshold, reranking, metadata filter, or citation mechanism.

### 6.5 SQLite tool imports (lines 51-56)

```python
# 3. Create a tool to open support tickets
import sqlite3
import random
import string
from datetime import datetime, timezone
from langchain_core.tools import tool
```

- `sqlite3` is the standard-library driver; no ORM.
- `random` and `string` generate ticket IDs.
- `datetime`/`timezone` generate timestamps.
- `@tool` converts ordinary Python functions into LangChain `StructuredTool` objects. The function name becomes the tool name, the type hints become the argument schema, and the docstring becomes the tool description.

### 6.6 `create_support_ticket` (lines 58-81)

```python
@tool
def create_support_ticket(employee_name: str, issue_type: str, description: str) -> str:
    """Create a new support ticket when the knowledge base cannot resolve the
    employee's issue. Only call this after you have collected the employee's
    name, the issue type, and a description of the problem."""

    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    ticket_id = "T-" + "".join(random.choices(string.digits, k=6))
    reported_time = datetime.now(timezone.utc).isoformat()

    cursor.execute(
        "INSERT INTO tickets (ticket_id, employee_name, issue_type, description, "
        "reported_time, status) VALUES (?, ?, ?, ?, ?, ?)",
        (ticket_id, employee_name, issue_type, description, reported_time, "open"),
    )
    conn.commit()
    conn.close()

    return (
        f"Support ticket {ticket_id} has been created for {employee_name}. "
        f"Issue type: {issue_type}. Status: open."
    )
```

Behavior:

- Opens a new SQLite connection to `DB_PATH`.
- Generates a ticket ID of the form `T-` followed by exactly six random digits (`random.choices(string.digits, k=6)`).
- Records `reported_time` as a timezone-aware ISO 8601 string, e.g. `2026-10-27T20:18:47.680138+00:00`.
- Inserts a row with `status="open"`.
- Does **not** set `updated_at`; it remains `NULL` until `update_ticket` is called.
- Returns a human-readable confirmation string that includes the ticket ID, employee name, issue type, and status.

Failure modes:

- **Ticket ID collision:** `ticket_id` is a `PRIMARY KEY`. There is no retry or uniqueness check. A collision raises `sqlite3.IntegrityError`, which is not caught by the tool or the graph. With a six-digit space, collisions are unlikely for a demo but not impossible.
- **Missing table:** if `init_db.py` has not run, the `INSERT` fails with `no such table: tickets`.
- **Database locked / disk error:** propagates as a `sqlite3` exception.
- **No input validation:** empty strings, names with unusual characters, and very long descriptions are accepted. SQL injection is not possible because values are parameterized, but data quality is unconstrained.
- **No audit trail:** the ticket row has no creator identity, source channel, or external system reference.

### 6.7 `check_vpn_user` (lines 84-120)

```python
@tool
def check_vpn_user(employee_name: str) -> str:
    """Check whether an employee currently has VPN access, and automatically
    reactivate them if their access is inactive. Only call this after a support
    ticket has been created and the employee has agreed to a status check."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute(
        "SELECT status FROM vpn_user_access WHERE employee_name = ?",
        (employee_name,),
    )
    row = cursor.fetchone()

    if row is None:
        conn.close()
        return (
            f"employee_name={employee_name}, status=inactive, "
            f"was_reactivated=False, vpn_access=False (employee not found in VPN system)"
        )

    status = row[0]
    was_reactivated = False
    if status == "inactive":
        cursor.execute(
            "UPDATE vpn_user_access SET status = ? WHERE employee_name = ?",
            ("active", employee_name),
        )
        conn.commit()
        status = "active"
        was_reactivated = True

    conn.close()
    return (
        f"employee_name={employee_name}, status={status}, "
        f"was_reactivated={was_reactivated}, vpn_access={status == 'active'}"
    )
```

Behavior:

- Looks up the employee by exact name (`=` comparison; SQLite's default `BINARY` collation is case-sensitive).
- If the employee is **not found**, returns a string with `status=inactive`, `was_reactivated=False`, `vpn_access=False`, and a parenthetical explanation. This overloads `status=inactive` to mean "not in the system", which is why the prompt interprets that combination as "not found".
- If the employee is found and `status == "inactive"`, **automatically updates** the row to `active`, commits, and returns `was_reactivated=True`.
- If the employee is found and already active, returns `was_reactivated=False`.
- A read-looking tool has a write side effect. This is a deliberate workflow shortcut but a significant semantic and security consideration: the model can reactivate access without a separate confirmation step at the code level.

Verified return values:

| Scenario | Return string |
|---|---|
| Alice, active | `employee_name=Alice Johnson, status=active, was_reactivated=False, vpn_access=True` |
| Unknown name | `employee_name=Nobody Here, status=inactive, was_reactivated=False, vpn_access=False (employee not found in VPN system)` |
| Bob, inactive | `employee_name=Bob Smith, status=active, was_reactivated=True, vpn_access=True` |

Failure modes:

- Missing table → `no such table: vpn_user_access`.
- Database locked/disk error → propagates.
- Case or whitespace mismatch → treated as "not found"; may lead to unnecessary provisioning.
- No authorization check: any caller can query or reactivate any name.

### 6.8 `update_ticket` (lines 123-152)

```python
@tool
def update_ticket(ticket_id: str, status: str, description: str) -> str:
    """Update an existing support ticket's status and append a short note to
    its description. status must be one of: open, in_progress, resolved,
    closed, pending."""
    valid_statuses = ["open", "in_progress", "resolved", "closed", "pending"]
    if status.lower() not in valid_statuses:
        return f"Invalid status '{status}'. Must be one of: {', '.join(valid_statuses)}."

    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("SELECT description FROM tickets WHERE ticket_id = ?", (ticket_id,))
    row = cursor.fetchone()
    if row is None:
        conn.close()
        return f"No ticket found with ID {ticket_id}."

    existing_description = row[0] or ""
    updated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    appended_description = f"{existing_description}\n\n[UPDATE {updated_at}]: {description}"

    cursor.execute(
        "UPDATE tickets SET status = ?, description = ?, updated_at = ? WHERE ticket_id = ?",
        (status.lower(), appended_description, updated_at, ticket_id),
    )
    conn.commit()
    conn.close()

    return f"Ticket {ticket_id} updated - status: {status.lower()}, note added."
```

Behavior:

- Validates `status` case-insensitively against a hardcoded list. The stored value is lowercase.
- Returns an error string (does not raise) for an invalid status or a missing ticket.
- Appends a note to the existing description in the format:

  ```text
  <existing description>

  [UPDATE YYYY-MM-DD HH:MM:SS]: <new note>
  ```

- Sets `updated_at` in `"%Y-%m-%d %H:%M:%S"` format. This differs from `reported_time`, which is ISO 8601 with `+00:00`. Both are UTC, but the textual formats are inconsistent.
- The full status list is duplicated in the tool docstring and the code (`valid_statuses`). The prompt refers to ticket states informally ("keep the ticket open", "close the ticket") but does not enumerate the full list. Drift is possible if the code and docstring are changed without updating the prompt's workflow wording.
- Does not validate that `description` is non-empty or short. The prompt says "short note"; the code does not enforce a length limit.

Verified return values:

| Scenario | Return string |
|---|---|
| Missing ticket | `No ticket found with ID T-000000.` |
| Invalid status | `Invalid status 'bogus'. Must be one of: open, in_progress, resolved, closed, pending.` |
| Success | `Ticket T-587103 updated - status: closed, note added.` |

Failure modes:

- Missing table → propagates.
- Database error → propagates.
- Status with leading/trailing whitespace → invalid (no `.strip()`).
- Ticket ID case/whitespace mismatch → treated as missing.
- Concurrent updates → last writer wins; no optimistic locking.

### 6.9 `provision_vpn_user` (lines 155-186)

```python
@tool
def provision_vpn_user(employee_name: str) -> str:
    """Provision VPN access for an employee who was not found in the VPN
    system. Only call this after the employee has agreed to have an account
    created."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute(
        "SELECT status FROM vpn_user_access WHERE employee_name = ?",
        (employee_name,),
    )
    row = cursor.fetchone()

    if row is not None:
        # Already exists somehow - just make sure they're active
        cursor.execute(
            "UPDATE vpn_user_access SET status = ? WHERE employee_name = ?",
            ("active", employee_name),
        )
        conn.commit()
        conn.close()
        return f"employee_name={employee_name}, status=active, user_already_existed=True"

    cursor.execute(
        "INSERT INTO vpn_user_access (employee_name, status) VALUES (?, ?)",
        (employee_name, "active"),
    )
    conn.commit()
    conn.close()

    return f"employee_name={employee_name}, status=active, user_already_existed=False"
```

Behavior:

- If the employee exists, forces `status="active"` and returns `user_already_existed=True`. This makes the tool effectively idempotent with respect to access state, but it also means a "provision" call can silently reactivate an existing account.
- If the employee does not exist, inserts a new row with `status="active"` and returns `user_already_existed=False`.
- The comment `# Already exists somehow - just make sure they're active` documents the intent.
- The prompt describes this as the assignment's account-creation step. The code itself has no notion of approval, ticket linkage, or provisioning audit.

Verified return values:

| Scenario | Return string |
|---|---|
| New user | `employee_name=Nobody Here, status=active, user_already_existed=False` |
| Existing user | `employee_name=Nobody Here, status=active, user_already_existed=True` |

Failure modes:

- Missing table → propagates.
- Duplicate concurrent insert → `sqlite3.IntegrityError` on the primary key (no `INSERT OR IGNORE` / upsert).
- No name validation or identity proof.
- No audit record of who provisioned whom or why.

### 6.10 Tool binding (lines 189-191)

```python
# 7. Bind the tools to the LLM
tools = [kb_tool, create_support_ticket, check_vpn_user, update_ticket, provision_vpn_user]
llm_with_tools = llm.bind_tools(tools)
```

- The list order is the order presented to the model. Tool names are unique.
- `bind_tools` produces a `RunnableBinding` that includes the tool schemas in each chat request.
- The model decides which tool to call; the code does not enforce a sequence beyond the system prompt.
- Tool schemas are generated from the `@tool`-decorated function signatures and docstrings. Verified schemas are listed in [Section 12](#12-tool-and-api-reference).

### 6.11 Graph state (lines 193-194)

```python
# 8. Define the Graph State
from langgraph.graph import MessagesState
```

- `MessagesState` is a `TypedDict` with a single key:

  ```python
  class MessagesState(TypedDict):
      messages: Annotated[list[AnyMessage], add_messages]
  ```

- The `add_messages` reducer appends new messages, coerces dicts to message objects, assigns missing IDs, and merges by ID. See [Section 10.1](#101-state-schema-and-reducer).
- There are no custom state fields for user identity, ticket ID, retrieval results, or workflow stage. All workflow context lives in the message history and in the model's reasoning.

### 6.12 System prompt (lines 196-247)

The prompt is the workflow policy. It is not enforced by code; it is instructions to the model.

<details>
<summary>Full system prompt (source lines 199-247)</summary>

```text
You are a helpful IT support assistant for Acme Corp. You assist employees with VPN-related issues.

Follow this process in order:
1. Always search the VPN knowledge base first for setup, troubleshooting, or configuration questions.
2. If the knowledge base cannot resolve the issue, collect the employee's  name, issue type, and a description, then create a support ticket. Never create ticket without asking the employee name first. Never invent, guess, or use a placeholder (such as "employee", "user", or "customer") for the employee's name — if you don't know it, ask them for it directly before calling create_support_ticket.
3. Immediately after creating a ticket, ask the employee if they'd like you to check their VPN account status to help resolve things faster.
4. If they agree, call check_vpn_user with their employee name, then respond based on the result:
   - status=active, was_reactivated=False: tell them their access is already active and ask them to try connecting again.
   - status=active, was_reactivated=True: tell them their account was inactive and you've reactivated it, and ask them to try connecting again.
   - status=inactive, was_reactivated=False: this means they are not in the VPN system at all. Ask: "I don't see you in the VPN system - would you like me to create a VPN account for you?"
5. If they agree to account creation, call provision_vpn_user with their employee name. Tell them their account has been created and ask them to try connecting.
   If they decline account creation, let them know you'll escalate this to the IT team, and call update_ticket to keep the ticket open with a note explaining this.
6. After telling them to try again (whether from reactivation or new provisioning), wait for their response:
   - If they say it's fixed, call update_ticket to close the ticket with a short note.
   - If they say it's still not working, call update_ticket to keep the ticket open with a short note.
7. If they decline the initial status check in step 3, let them know you'll leave the ticket open for the IT team.

Never call update_ticket in the same turn as check_vpn_user or provision_vpn_user. Always wait for the employee to confirm whether the issue is fixed after asking them to try again, and only then call update_ticket based on what they say.

Whenever a tool returns information such as a ticket ID or a status, you must repeat that exact value back to the user word-for-word in your reply. Never paraphrase away specific details like ticket IDs, statuses, or employee names.

Always be polite, concise, and stay focused on VPN-related topics only.
```

</details>

Important details:

- The source uses backslash line continuations at the end of many lines inside the triple-quoted string. Python removes the escaped newline, so the runtime prompt is more paragraph-like than the source line breaks suggest. The displayed text above reflects the logical prompt content, not a byte-for-byte source dump.
- Step 2 says "create ticket" (missing "a"); the model still understands it.
- The prompt contains a double space in "employee's  name" on the source line; this is harmless.
- The prompt instructs the model to **always search the knowledge base first**. The graph does not enforce this; the model could call a SQLite tool first.
- The prompt instructs **not to call `update_ticket` in the same turn** as `check_vpn_user` or `provision_vpn_user`. The graph does not enforce this; the model could emit both tool calls in one AI message, and `ToolNode` would execute both.
- The prompt instructs **exact value repetition** for ticket IDs and statuses. This is a model behavior requirement, not a code guarantee.
- The prompt restricts scope to VPN topics. There is no separate classifier or hard refusal path; off-topic handling is probabilistic.
- The prompt assumes the retrieved guide is Acme's internal guide. The actual PDF is a Forcepoint vendor guide.

### 6.13 `chatbot` node (lines 250-253)

```python
def chatbot(state: MessagesState):
    messages = [SystemMessage(content=SYSTEM_PROMPT)] + state["messages"]
    response = llm_with_tools.invoke(messages)
    return {"messages": [response]}
```

What it does:

- Prepends a fresh `SystemMessage` on every call. The system prompt is not part of `state["messages"]` and is not persisted by the reducer.
- Invokes the tool-bound LLM synchronously with the full message history.
- Returns a dict containing exactly one new `AIMessage`. LangGraph merges it into state via `add_messages`.

Implications:

- In a tool loop, the system prompt is sent twice per user turn: once for the initial model call and once for the post-tool call.
- The full history grows without truncation; token usage grows each turn.
- The node has no error handling, retries, timeouts, or callbacks.
- The node does not inspect or validate the model's tool calls; it returns them to the graph.

### 6.14 Graph construction (lines 256-266)

```python
# 10. Connect everything into a Graph
from langgraph.graph import StateGraph, START, END
from langgraph.prebuilt import ToolNode, tools_condition

graph_builder = StateGraph(MessagesState)
graph_builder.add_node("chatbot", chatbot)
graph_builder.add_node("tools", ToolNode(tools=tools))
graph_builder.add_edge(START, "chatbot")
graph_builder.add_conditional_edges("chatbot", tools_condition)
graph_builder.add_edge("tools", "chatbot")
agent = graph_builder.compile()
```

What it does:

- Creates a `StateGraph` over `MessagesState`.
- Adds two nodes:
  - `chatbot`: the LLM call.
  - `tools`: a prebuilt `ToolNode` that executes tool calls.
- Adds a normal edge from `START` to `chatbot`.
- Adds a conditional edge from `chatbot` using `tools_condition`. The function returns either `"tools"` (if the last message has tool calls) or `"__end__"`.
- Adds a normal edge from `tools` back to `chatbot`, forming the ReAct loop.
- Compiles the graph without a checkpointer.

The compiled graph's Mermaid representation (from `agent.get_graph().draw_mermaid()`) is:

```mermaid
flowchart TD
    START(["__start__"]) --> chatbot["chatbot"]
    chatbot -.->|"no tool calls"| END(["__end__"])
    chatbot -.->|"tool calls"| tools["tools"]
    tools --> chatbot
```

- There is no explicit `chatbot → END` normal edge; the conditional edge returns `__end__`.
- `compile()` without `checkpointer=` means no state persistence between invocations.
- No `interrupt_before` / `interrupt_after`, no `store`, no `cache`.

### 6.15 CLI loop (lines 268-278)

```python
if __name__ == "__main__":
    print("Agent ready. Type 'quit' to exit.\n")
    conversation = []
    while True:
        user_input = input("You: ")
        if user_input.lower() in ("quit", "exit"):
            break
        conversation.append({"role": "user", "content": user_input})
        result = agent.invoke({"messages": conversation})
        conversation = result["messages"]
        print("Agent:", conversation[-1].text, "\n")
```

Behavior:

- `conversation` starts as an empty list.
- Each turn appends a dict with `role` and `content`. After the first turn, the list contains LangChain message objects, so subsequent appends create a mixed list until `add_messages` normalizes it.
- `agent.invoke` is synchronous and blocking.
- `conversation` is replaced with the full returned message list after every turn.
- `.text` extracts the text from the final `AIMessage`. This is required because the native Gemini integration returns content blocks; `.content` may be a list of blocks rather than a string.
- `quit`/`exit` are matched case-insensitively but not trimmed. `" quit "` is sent to the model.
- There is no exception handling. A `KeyboardInterrupt`, `EOFError`, provider error, SQLite error, or graph error terminates the process.
- There is no persistence. Restarting the process starts a new empty conversation.
- There is no history truncation or summarization. Long sessions grow until the model context limit or provider quota is reached.

### 6.16 Cross-cutting concerns in `tech_support_agent.py`

| Concern | Current behavior | Risk |
|---|---|---|
| Error handling | None at application level; tool validation returns strings for two cases | Provider/DB errors crash the CLI |
| Transactions | Each tool commits independently | Partial workflow state if a later step fails |
| Connection management | `sqlite3.connect` / `close` per tool, no `try/finally` | Connection leak on exception until GC |
| Logging | None | No audit trail or diagnostics |
| Concurrency | None; synchronous single process | SQLite locks, last-writer-wins |
| Input validation | Only `update_ticket` status validation | Arbitrary names/text accepted |
| Authorization | None | Any user can mutate any record |
| Observability | No tracing/metrics | Failures are opaque |
| Rate limiting | None | Free-tier 429s surface as exceptions |
| Secrets | Key read from `.env` | `.env` is tracked in Git |

---

## 7. `build_knowledge_base.py` Deep Dive

File length: **37 lines**. This is a one-off build script, not imported by the runtime agent.

### 7.1 Line-by-line

| Lines | Code / behavior | Notes |
|---:|---|---|
| 1-3 | `import os`, `load_dotenv(override=True)` | Loads `.env` relative to this script's directory |
| 5-8 | Define `GEMINI_BASE_URL`, read `GEMINI_API_KEY` | Same constants as the agent |
| 10-14 | `PyPDFLoader("vpn_user_guide.pdf")`, `loader.load()` | PDF path is relative to the current working directory |
| 16-20 | `RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=200)`, `split_documents` | Produces 59 chunks from 28 pages |
| 22-33 | Construct `OpenAIEmbeddings` against Gemini, `FAISS.from_documents(chunks, embeddings)` | Embeds all chunks and builds an L2 index |
| 35-37 | `vectorstore.save_local("faiss_index")`, print summary | Writes `index.faiss` and `index.pkl`; path is CWD-relative |

### 7.2 Pipeline

```mermaid
flowchart LR
    PDF["vpn_user_guide.pdf<br/>28 pages"] --> LOAD["PyPDFLoader"]
    LOAD --> DOCS["28 Document objects"]
    DOCS --> SPLIT["RecursiveCharacterTextSplitter<br/>chunk_size=1000, overlap=200"]
    SPLIT --> CHUNKS["59 chunks"]
    CHUNKS --> EMB["OpenAIEmbeddings<br/>gemini-embedding-2<br/>base_url=Gemini OpenAI-compatible"]
    EMB --> FAISS["FAISS.from_documents<br/>IndexFlatL2, 3072 dims"]
    FAISS --> SAVE["save_local('faiss_index')"]
    SAVE --> FILES["index.faiss + index.pkl"]
```

### 7.3 Verified output

The actual build run produced:

```text
Knowledge base created from 28 pages, 59 chunks.
```

Runtime inspection of the resulting index:

- `index.faiss`: 708 KB
- `index.pkl`: 54 KB
- Vector count: 59
- Dimension: 3072
- Index type: `IndexFlatL2`

### 7.4 PDF provenance and branding mismatch

The PDF metadata and extracted text identify it as:

- Title: *Forcepoint VPN Client version 6.8 or higher for Windows User Guide*
- Author metadata: `Forcepoint`
- 28 pages
- 40,291 extracted characters
- 135 occurrences of "Forcepoint"
- 0 occurrences of "Acme"

The tool description and system prompt describe the corpus as "Acme Corp's internal VPN user guide". That is a **branding/wording mismatch**, not a functional bug: the retriever works, but the assistant is told to treat a vendor guide as an internal Acme document. For a real deployment, either replace the PDF with an internal guide or update the prompt/tool description to match the source.

### 7.5 Rebuild behavior and limitations

- Re-running the script re-embeds all chunks and overwrites `faiss_index/index.faiss` and `index.pkl`.
- It does not version the index, record the embedding model, or clean stale files.
- It does not detect whether the PDF changed; a rebuild is manual.
- It uses relative paths for both input and output, so it must be run from the project root (or the paths must be adjusted).
- It requires a valid `GEMINI_API_KEY` and network access.
- Free-tier embedding quotas/rate limits apply.
- If the embedding model changes, the index dimension may change and existing queries may fail or return poor results.

---

## 8. `init_db.py` Deep Dive

File length: **51 lines**. This is a one-off bootstrap script.

### 8.1 Schema

```sql
CREATE TABLE IF NOT EXISTS tickets (
    ticket_id      TEXT PRIMARY KEY,
    employee_name  TEXT NOT NULL,
    issue_type     TEXT NOT NULL,
    description    TEXT NOT NULL,
    reported_time  TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'open',
    updated_at     TEXT
);

CREATE TABLE IF NOT EXISTS vpn_user_access (
    employee_name  TEXT PRIMARY KEY,
    status         TEXT NOT NULL DEFAULT 'inactive'
);
```

Schema characteristics:

- `ticket_id` and `employee_name` are text primary keys; SQLite creates automatic unique indexes.
- No foreign key between `tickets.employee_name` and `vpn_user_access.employee_name`.
- No `CHECK` constraints on `status`; valid values are enforced only by `update_ticket` and convention.
- No indexes on `employee_name` in `tickets`, `status`, or timestamps.
- Timestamps are stored as text, not SQLite date types.
- `updated_at` is nullable; `create_support_ticket` leaves it `NULL`.

### 8.2 Seed data

```python
SEED_USERS = [
    ("Alice Johnson", "active"),
    ("Bob Smith", "inactive"),
]
```

`INSERT OR IGNORE` seeds these users only if they do not already exist. Alice is active; Bob is inactive so the reactivation path can be demonstrated. Any other name is "not found" and exercises provisioning.

### 8.3 `main()`

```python
def main() -> None:
    conn = sqlite3.connect(DB_PATH)
    conn.executescript(SCHEMA)
    conn.executemany(
        "INSERT OR IGNORE INTO vpn_user_access (employee_name, status) VALUES (?, ?)",
        SEED_USERS,
    )
    conn.commit()
    conn.close()
    print(f"Database ready at {DB_PATH}")
```

- `executescript` creates tables if absent.
- `executemany` with `INSERT OR IGNORE` seeds missing users.
- The DB path is absolute relative to `init_db.py`, matching the agent's `DB_PATH`.
- Running the script twice is safe in the sense that it does not duplicate rows.

### 8.4 Docstring vs. actual reset behavior

The module docstring says:

```text
Run this once (or any time you want to reset the demo data):
```

But the implementation **does not reset existing data**:

- It does not delete tickets.
- It does not reset existing VPN statuses.
- If Bob is already `active`, `INSERT OR IGNORE` leaves him active; it does not restore the seeded `inactive` state.
- If a user was provisioned, the script leaves them in place.

This was verified in a temporary database: after manually setting Bob to `active` and inserting a ticket, re-running `init_db.main()` left Bob active and left the ticket untouched. Treat the docstring as misleading; use explicit SQL or delete the DB file to truly reset.

### 8.5 ER diagram

```mermaid
erDiagram
    TICKETS {
        TEXT ticket_id PK
        TEXT employee_name
        TEXT issue_type
        TEXT description
        TEXT reported_time
        TEXT status
        TEXT updated_at
    }
    VPN_USER_ACCESS {
        TEXT employee_name PK
        TEXT status
    }
```

There is no declared relationship between the two tables. `tickets.employee_name` is a free-text name, not a foreign key.

### 8.6 Current database state

At documentation time, `support_demo.db` contained verification data:

**`tickets`**

| ticket_id | employee_name | issue_type | status | reported_time | updated_at |
|---|---|---|---|---|---|
| `T-587103` | `Bob Smith` | `VPN connection failure` | `closed` | `2026-10-27T20:18:47.680138+00:00` | `2026-10-27 20:19:30` |

The description contains the original issue plus an appended update note.

**`vpn_user_access`**

| employee_name | status |
|---|---|
| `Alice Johnson` | `active` |
| `Bob Smith` | `active` |

This is test data from the end-to-end run, not the original seed state. To re-test Bob's reactivation path, set him back to `inactive` manually:

```bash
sqlite3 support_demo.db "UPDATE vpn_user_access SET status='inactive' WHERE employee_name='Bob Smith';"
```

To fully reset, remove the DB file and re-run `init_db.py`:

```bash
rm support_demo.db
.venv/bin/python init_db.py
```

---

## 9. Data Model and Persistence

### 9.1 SQLite tables

#### `tickets`

| Column | Type | Constraints | Meaning |
|---|---|---|---|
| `ticket_id` | TEXT | PRIMARY KEY | `T-` + six random digits |
| `employee_name` | TEXT | NOT NULL | Self-reported employee name |
| `issue_type` | TEXT | NOT NULL | Model-supplied category |
| `description` | TEXT | NOT NULL | Original description plus appended update notes |
| `reported_time` | TEXT | NOT NULL | ISO 8601 UTC timestamp with offset |
| `status` | TEXT | NOT NULL, DEFAULT `'open'` | One of the values validated by `update_ticket` |
| `updated_at` | TEXT | NULL | `YYYY-MM-DD HH:MM:SS` UTC, set by `update_ticket` |

#### `vpn_user_access`

| Column | Type | Constraints | Meaning |
|---|---|---|---|
| `employee_name` | TEXT | PRIMARY KEY | Exact-match lookup key |
| `status` | TEXT | NOT NULL, DEFAULT `'inactive'` | Conventionally `active` or `inactive` |

### 9.2 SQLite behavior details

- **Case sensitivity:** default `BINARY` collation means `"Bob Smith"` and `"bob smith"` are different keys.
- **No foreign keys:** ticket names are independent of VPN user names.
- **No status constraints:** direct SQL can insert arbitrary status values.
- **No audit table:** updates are appended into the ticket description, not stored as separate rows.
- **No migration mechanism:** schema changes require manual intervention.
- **No connection pooling:** each tool opens and closes its own connection.
- **No WAL mode:** default journal mode; concurrent writers may block.
- **No explicit timeout:** `sqlite3.connect` uses the default timeout (5 seconds in CPython).
- **No `try/finally`:** an exception before `conn.close()` can leave the connection open until garbage collection.

### 9.3 FAISS persistence

| File | Contents | Size |
|---|---|---:|
| `faiss_index/index.faiss` | Binary FAISS index (59 × 3072 float vectors) | 708 KB |
| `faiss_index/index.pkl` | Pickled docstore and index-to-document mapping | 54 KB |

The index is read-only at agent runtime. It is rebuilt by `build_knowledge_base.py`.

Security: `index.pkl` is deserialized with `allow_dangerous_deserialization=True`. Pickle can execute arbitrary code. Treat the index directory as trusted build output.

### 9.4 Conversation persistence

- The only conversation memory is the `conversation` list in the CLI process (`tech_support_agent.py:270-277`).
- LangGraph is compiled without a checkpointer (`tech_support_agent.py:266`), so `agent.invoke` does not persist state between calls.
- There is no `thread_id`, no `config={"configurable": {"thread_id": ...}}`, and no resume support.
- Restarting the CLI loses the conversation but preserves SQLite data and the FAISS index.
- Multiple concurrent CLI processes do not share conversation state; they share the SQLite file and can contend for locks.

### 9.5 Data lifecycle

```mermaid
flowchart LR
    INIT["init_db.py"] --> DB[("support_demo.db")]
    PDF["vpn_user_guide.pdf"] --> BUILD["build_knowledge_base.py"]
    BUILD --> IDX[("faiss_index/")]
    DB --> AGENT["tech_support_agent.py"]
    IDX --> AGENT
    AGENT -->|"tool writes"| DB
    AGENT -->|"retrieval reads"| IDX
    AGENT -->|"process exit"| LOST["Conversation lost"]
```

---

## 10. LangGraph Internals

### 10.1 State schema and reducer

`MessagesState` (installed `langgraph==1.2.9`) is:

```python
class MessagesState(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]
```

`add_messages` semantics relevant to this project:

1. Coerces non-list inputs to lists.
2. Converts message-like inputs (including `{"role": ..., "content": ...}` dicts) into typed `BaseMessage` objects via `convert_to_messages`.
3. Assigns a UUID to any message without an `id`.
4. Merges by `id`: an incoming message with an existing `id` replaces the stored message; a new `id` is appended.
5. Supports `RemoveMessage` for deletion, including `REMOVE_ALL_MESSAGES`.
6. Returns a new merged list.

Consequences:

- The CLI can append a plain dict on every turn; the reducer converts it to a `HumanMessage`.
- The CLI's `conversation = result["messages"]` assignment is necessary because the reducer returns a new list; the original input list is not the canonical state.
- Message IDs are stable across turns, which is why appending and merging works.
- The state contains no fields other than `messages`.

### 10.2 Nodes and edges

| Element | Definition | Behavior |
|---|---|---|
| `START` | LangGraph sentinel | Entry point; edge to `chatbot` |
| `chatbot` | `chatbot` function | Prepends system prompt, calls LLM, returns one AI message |
| `tools` | `ToolNode(tools=tools)` | Executes tool calls in the last AI message |
| Conditional edge | `tools_condition` | Returns `"tools"` or `"__end__"` |
| `END` | LangGraph sentinel | Terminates the invocation |

### 10.3 Conditional routing logic

Installed `tools_condition` behavior (source inspection):

```python
if isinstance(state, list):
    ai_message = state[-1]
elif (isinstance(state, dict) and (messages := state.get(messages_key, []))) or (
    messages := getattr(state, messages_key, [])
):
    ai_message = messages[-1]
else:
    raise ValueError(...)
if hasattr(ai_message, "tool_calls") and len(ai_message.tool_calls) > 0:
    return "tools"
return "__end__"
```

- It inspects only the **last** message.
- It routes to `tools` if that message has a non-empty `tool_calls` list.
- Otherwise it ends the graph.
- It assumes the last message is an AI message when tool calls are present. If a non-AI message with a `tool_calls` attribute appeared last, behavior would still follow the attribute check.

### 10.4 ToolNode behavior

- Executes the tool calls present in the last `AIMessage`.
- Returns one `ToolMessage` per tool call, each with the corresponding `tool_call_id`.
- Default `messages_key="messages"`, matching `MessagesState`.
- Default `handle_tool_errors` is `_default_handle_tool_errors`, which:
  - Converts `ToolInvocationError` (for example, invalid tool arguments) into an error string.
  - **Re-raises all other exceptions.**

This matters for this project:

- An invalid `update_ticket` status or missing ticket is handled inside the tool and returned as a normal string, so the graph continues.
- A SQLite `OperationalError` (missing table, locked DB) or `IntegrityError` (ticket ID collision) is **not** a `ToolInvocationError`; it propagates and aborts the graph invocation.
- The CLI does not catch it, so the process exits.

### 10.5 Loop termination and recursion limit

- The graph loops `chatbot → tools → chatbot` until the model emits an AI message with no tool calls.
- The installed LangGraph default recursion limit is **10,007** (`.venv/lib/python3.12/site-packages/langgraph/_internal/_config.py:32`), not the older 25-step default.
- It can be overridden with the `LANGGRAPH_DEFAULT_RECURSION_LIMIT` environment variable or per-invocation config.
- A model that keeps calling tools can therefore run for many steps, consuming tokens and time before the limit is reached. There is no project-specific step cap.

### 10.6 LangGraph features not used

| Feature | Status | Consequence |
|---|---|---|
| Checkpointer (`SqliteSaver`, `MemorySaver`, etc.) | ❌ | No durable sessions or resume |
| `thread_id` / configurable state | ❌ | No multi-conversation isolation |
| `interrupt_before` / `interrupt_after` | ❌ | No human approval gates |
| `Command` / `Send` | ❌ | No dynamic routing or map-reduce |
| Subgraphs | ❌ | No multi-agent decomposition |
| Parallel branches | ❌ | Tool calls are handled by one ToolNode |
| Streaming (`stream`, `astream`) | ❌ | CLI waits for the full response |
| Store / long-term memory | ❌ | No cross-session memory |

### 10.7 Invocation contract

```python
result = agent.invoke({"messages": conversation})
```

- Input: a dict with a `messages` key.
- Output: a dict with the merged `messages` list (and any other state keys, of which there are none).
- No `config` is passed, so library defaults apply for recursion limit, callbacks, and durability.
- The call is synchronous. There is no `ainvoke`, `stream`, or `astream` usage.

---

## 11. LLM Integration

### 11.1 Chat provider

| Property | Value |
|---|---|
| Class | `langchain_google_genai.ChatGoogleGenerativeAI` |
| Package | `langchain-google-genai==4.4.2` |
| Model | `gemini-3.6-flash` |
| Auth | `GEMINI_API_KEY` passed explicitly |
| Thinking | `thinking_level="minimal"` |
| Temperature | Not set; Gemini 3.6 uses fixed sampling defaults |
| Endpoint | Native Google GenAI SDK default (not `GEMINI_BASE_URL`) |
| Streaming | Not used |
| Max tokens | Not set; provider default |
| Timeout / retries | Not set; SDK defaults |

### 11.2 Thought signatures

Gemini 3 function-call responses include a **thought signature** that must be echoed back when the tool result is sent to the model. The native integration preserves this signature in the AI message content blocks; in `langchain-google-genai==4.4.2` it is represented under `extras.signature` in the content block (verified in the installed integration source).

Why this matters:

- A `ChatOpenAI` client pointed at Gemini's OpenAI-compatible endpoint dropped the signature.
- The second model call in a tool loop then failed with:

  ```text
  400 INVALID_ARGUMENT
  Function call is missing a thought_signature in functionCall parts.
  ```

- The project switched to the native integration to fix this. Do not switch back to the OpenAI-compatible chat path for Gemini 3 tool loops unless signature preservation is implemented.

### 11.3 Tool-calling protocol

```mermaid
sequenceDiagram
    participant C as chatbot
    participant L as Gemini
    participant T as ToolNode
    C->>L: messages + tool schemas (bind_tools)
    L-->>C: AIMessage with tool_calls
    C-->>T: state with AIMessage
    T->>T: execute each tool
    T-->>C: ToolMessage(s)
    C->>L: messages + tool results
    L-->>C: final AIMessage (no tool_calls)
```

- Tool schemas are generated from the `@tool` functions.
- The model emits OpenAI-style `tool_calls` with `name`, `args`, and `id`.
- `ToolNode` maps each call to the corresponding tool and returns a `ToolMessage` with the same `id`.
- The model sees the tool result as a message with role `tool`.

### 11.4 Message/content shape

The native Gemini integration returns `AIMessage.content` as a list of content blocks, not necessarily a plain string. The CLI uses `.text` (`tech_support_agent.py:278`), which concatenates text blocks. This was verified:

```python
AIMessage(content=[{"type": "text", "text": "hello"}]).text  # "hello"
```

If you replace the LLM class or downgrade LangChain, verify that `.text` remains available; otherwise adapt the print logic.

### 11.5 Embeddings

| Property | Value |
|---|---|
| Class | `langchain_openai.OpenAIEmbeddings` |
| Model | `gemini-embedding-2` |
| Endpoint | `https://generativelanguage.googleapis.com/v1beta/openai/` |
| Auth | `GEMINI_API_KEY` passed explicitly |
| `check_embedding_ctx_length` | `False` — send raw text, not OpenAI-tokenized input |
| `encoding_format` | `"float"` via `model_kwargs` |
| Output dimension | 3072 (verified) |
| Provider cost tier | Gemini free tier at time of writing |

The class name is an implementation detail: it is an OpenAI-compatible HTTP client, not a call to OpenAI.

### 11.6 Latency and free-tier behavior

Observed during verification on the same machine and network:

- `gemini-3.6-flash`, `thinking_level="minimal"`: roughly 1–2 seconds per model call in a tool loop.
- `gemini-3.8-flash`: roughly 20 seconds for a simple call and up to ~209 seconds for a post-tool call.
- These timings are provider- and load-dependent; they are not guarantees.

Free-tier caveats:

- Requests are rate-limited; 429 errors surface as exceptions.
- Free-tier content may be used by the provider to improve products, depending on the provider's terms at the time.
- Model names and availability can change; a 404 means the model alias is no longer available to the account.
- The code has no fallback model, retry, or quota handling.

### 11.7 Not implemented in the LLM layer

- No streaming.
- No token counting or cost accounting.
- No `max_tokens`, timeout, or retry configuration.
- No callbacks/tracing (LangSmith or otherwise).
- No response caching.
- No content safety filters beyond provider defaults.
- No fallback provider/model.
- No structured output / JSON mode.

---

## 12. Tool and API Reference

### 12.1 Tool summary

| Tool | Signature | Required args | Side effects | Returns |
|---|---|---|---|---|
| `search_vpn_knowledge_base` | `(query: str)` | `query` | None (read-only FAISS) | Joined text of top 4 documents |
| `create_support_ticket` | `(employee_name: str, issue_type: str, description: str)` | all three | Inserts a ticket | Confirmation string with ticket ID |
| `check_vpn_user` | `(employee_name: str)` | `employee_name` | May reactivate an inactive user | Status string |
| `update_ticket` | `(ticket_id: str, status: str, description: str)` | all three | Updates ticket status and description | Confirmation or error string |
| `provision_vpn_user` | `(employee_name: str)` | `employee_name` | Inserts or reactivates a VPN user | Status string with `user_already_existed` |

### 12.2 `search_vpn_knowledge_base`

- **Schema:** one required string `query`.
- **Implementation:** `create_retriever_tool` over `vectorstore.as_retriever(search_kwargs={"k": 4})`.
- **Output:** `"\n\n".join(document.page_content for document in top_4_docs)`.
- **No metadata/citations:** page numbers and source file names are not returned.
- **No score threshold:** always returns up to 4 documents, even if irrelevant.
- **Failure modes:** missing index (import-time), embedding API error (runtime), provider rate limit.

### 12.3 `create_support_ticket`

- **Schema:** three required strings.
- **SQL:** parameterized `INSERT` into `tickets`.
- **ID:** `T-` + 6 random digits.
- **Timestamp:** `datetime.now(timezone.utc).isoformat()`.
- **Status:** always `open`.
- **`updated_at`:** `NULL`.
- **Return:** `Support ticket <id> has been created for <name>. Issue type: <type>. Status: open.`
- **Error behavior:** no in-tool handling for DB errors or ID collisions.

### 12.4 `check_vpn_user`

- **Schema:** one required string.
- **SQL:** parameterized `SELECT`; conditional `UPDATE`.
- **Side effect:** reactivates an `inactive` user.
- **Return formats:** see [Section 6.7](#67-check_vpn_user-lines-84-120).
- **Error behavior:** not-found is a normal string; DB errors propagate.

### 12.5 `update_ticket`

- **Schema:** three required strings.
- **Validation:** status must be one of `open`, `in_progress`, `resolved`, `closed`, `pending` (case-insensitive).
- **SQL:** parameterized `SELECT` then `UPDATE`.
- **Description mutation:** appends `\n\n[UPDATE <timestamp>]: <note>`.
- **Return formats:** see [Section 6.8](#68-update_ticket-lines-123-152).
- **Error behavior:** invalid status and missing ticket return strings; DB errors propagate.

### 12.6 `provision_vpn_user`

- **Schema:** one required string.
- **SQL:** parameterized `SELECT`, then `UPDATE` or `INSERT`.
- **Side effect:** ensures the user is `active`.
- **Return formats:** see [Section 6.9](#69-provision_vpn_user-lines-155-186).
- **Error behavior:** duplicate concurrent insert can raise; DB errors propagate.

### 12.7 External APIs

| API | Used by | Endpoint | Auth |
|---|---|---|---|
| Gemini chat completions | `ChatGoogleGenerativeAI` | Native Google GenAI SDK default | `GEMINI_API_KEY` |
| Gemini embeddings | `OpenAIEmbeddings` | `https://generativelanguage.googleapis.com/v1beta/openai/` | `GEMINI_API_KEY` |
| No other HTTP APIs | — | — | — |

There is no REST/HTTP server, no webhook, and no external ticketing integration. "Support tickets" are rows in the local SQLite database.

---

## 13. Configuration Reference

### 13.1 Environment variables

| Variable | Required | Consumer | Notes |
|---|---|---|---|
| `GEMINI_API_KEY` | Yes | `tech_support_agent.py:12`, `build_knowledge_base.py:8` | Used for both chat and embeddings. No validation at read time. |
| `OPENAI_API_KEY` | No | None in current code | Present in `.env` but unused. Legacy from an earlier OpenAI-based version. |
| `OPENAI_BASE_URL` | No | None in current code | Observed in the development shell, not read by project code. Explicit `base_url` is passed to embeddings, and chat uses the native Google SDK. |
| `OPENAI_MODEL` | No | None in current code | Observed in the development shell; not read by project code. |
| `LANGGRAPH_DEFAULT_RECURSION_LIMIT` | No | LangGraph library | Overrides the default 10,007 recursion limit if set. |

`.env` is loaded with `override=True` in both scripts, so values in `.env` take precedence over process environment variables.

### 13.2 Hardcoded constants

| Constant | Location | Value |
|---|---|---|
| Chat model | `tech_support_agent.py:20` | `gemini-3.6-flash` |
| Thinking level | `tech_support_agent.py:22` | `minimal` |
| Embedding model | `tech_support_agent.py:31`, `build_knowledge_base.py:27` | `gemini-embedding-2` |
| Embedding base URL | `tech_support_agent.py:11`, `build_knowledge_base.py:7` | `https://generativelanguage.googleapis.com/v1beta/openai/` |
| Retriever top-k | `tech_support_agent.py:40` | `4` |
| Chunk size | `build_knowledge_base.py:19` | `1000` |
| Chunk overlap | `build_knowledge_base.py:19` | `200` |
| Database path | `tech_support_agent.py:7`, `init_db.py:11` | `<repo>/support_demo.db` |
| FAISS path | `tech_support_agent.py:38`, `build_knowledge_base.py:36` | `faiss_index` (CWD-relative) |
| PDF path | `build_knowledge_base.py:13` | `vpn_user_guide.pdf` (CWD-relative) |
| Ticket ID prefix/length | `tech_support_agent.py:67` | `T-` + 6 digits |
| Valid ticket statuses | `tech_support_agent.py:129` | `open`, `in_progress`, `resolved`, `closed`, `pending` |
| Seed users | `init_db.py:32-35` | Alice active, Bob inactive |
| System prompt | `tech_support_agent.py:199-247` | See [Section 6.12](#612-system-prompt-lines-196-247) |

### 13.3 Dependency pins

`requirements.txt`:

```text
langgraph==1.2.9
langchain==1.3.14
langchain-openai==1.4.1
langchain-community==0.4.2
langchain-text-splitters==1.1.2
pypdf==5.9.0
faiss-cpu==1.14.3
python-dotenv==1.2.2
langchain-google-genai==4.4.2
```

Installed transitive versions observed:

- `langchain-core==1.6.12`
- `openai==2.54.0`
- Python `3.12.15`

`langchain-community==0.4.2` emits a deprecation warning at import: it is being sunset, and `PyPDFLoader`/`FAISS` should eventually migrate to standalone integration packages.

### 13.4 File permissions and line endings

| File | Mode | Notes |
|---|---|---|
| `.env` | `644` (`-rw-r--r--`) | Readable by other local users; contains keys |
| `support_demo.db` | `644` | Readable/writable by other local users |
| `faiss_index/index.faiss` | `644` | Readable by other local users |
| `tech_support_agent.py` | CRLF line endings | `.gitattributes` normalizes to LF on commit |
| `build_knowledge_base.py` | LF | — |
| `init_db.py` | LF | — |

---

## 14. Setup and Execution

### 14.1 Prerequisites

- Python 3.10 or newer (the verified environment uses 3.12.15).
- Network access to Google Gemini.
- A Gemini API key from Google AI Studio.
- macOS/Linux shell (the project was verified on macOS with an Apple M4, 16 GB RAM).
- The repository's `.venv` is already populated, but a clean setup should use `requirements.txt`.

### 14.2 Install dependencies

From the project root:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Do not rely on `pyproject.toml` for dependencies; its `dependencies` list is empty.

### 14.3 Configure `.env`

Create `.env` in the project root:

```dotenv
GEMINI_API_KEY=your-gemini-key-here
```

`OPENAI_API_KEY` is not required by the current code. If you keep it, understand that it is unused and should not be committed.

### 14.4 Bootstrap the database

```bash
.venv/bin/python init_db.py
```

Expected output:

```text
Database ready at /path/to/langgraph-demo/support_demo.db
```

This creates the two tables and seeds Alice (active) and Bob (inactive) if they do not exist.

### 14.5 Build the vector index

```bash
.venv/bin/python build_knowledge_base.py
```

Expected output:

```text
Knowledge base created from 28 pages, 59 chunks.
```

This requires a valid Gemini key and network access. It writes `faiss_index/index.faiss` and `index.pkl`.

### 14.6 Run the agent

```bash
.venv/bin/python tech_support_agent.py
```

Expected startup:

```text
Agent ready. Type 'quit' to exit.
```

Example interaction:

```text
You: My VPN client won't connect. How do I troubleshoot it?
Agent: Here are some common troubleshooting steps from our VPN knowledge base: ...
You: I'm Bob Smith and it's still not working. Please create a support ticket.
Agent: Support ticket T-123456 has been created for Bob Smith...
You: Yes, please check my VPN account status.
Agent: Your VPN account for Bob Smith was previously inactive, but I have reactivated it...
You: It's working now, thanks!
Agent: ... I have updated ticket T-123456 to status closed...
```

The exact wording and ticket ID vary.

### 14.7 Working-directory requirements

| Operation | Path resolution | Must run from project root? |
|---|---|---|
| `.env` load | Script directory | No, but `.env` must be near the script |
| `support_demo.db` | `__file__`-relative | No |
| `faiss_index` | CWD-relative | **Yes** |
| `vpn_user_guide.pdf` | CWD-relative | **Yes** |
| `build_knowledge_base.py` output | CWD-relative | **Yes** |

Recommended: always run from the project root.

### 14.8 Reset and rebuild

Full reset:

```bash
rm support_demo.db
rm -rf faiss_index
.venv/bin/python init_db.py
.venv/bin/python build_knowledge_base.py
```

Re-test Bob's reactivation path without deleting tickets:

```bash
sqlite3 support_demo.db "UPDATE vpn_user_access SET status='inactive' WHERE employee_name='Bob Smith';"
```

Rebuild only the index after changing the PDF:

```bash
.venv/bin/python build_knowledge_base.py
```

### 14.9 Inspect the database

Using DB Browser for SQLite:

```bash
open -a "DB Browser for SQLite" support_demo.db
```

Using the `sqlite3` CLI:

```bash
sqlite3 support_demo.db ".schema"
sqlite3 support_demo.db "SELECT * FROM tickets;"
sqlite3 support_demo.db "SELECT * FROM vpn_user_access;"
```

### 14.10 Verification commands

Compile check:

```bash
.venv/bin/python -m py_compile tech_support_agent.py build_knowledge_base.py init_db.py
```

Graph introspection:

```bash
.venv/bin/python -c "
import tech_support_agent as tsa
print(tsa.agent.get_graph().draw_mermaid())
"
```

Tool schema introspection:

```bash
.venv/bin/python -c "
import tech_support_agent as tsa
for t in tsa.tools:
    print(t.name, t.args)
"
```

FAISS introspection:

```bash
.venv/bin/python -c "
import tech_support_agent as tsa
print(tsa.vectorstore.index.ntotal, tsa.vectorstore.index.d)
"
```

---

## 15. Debugging and Observability

### 15.1 Failure matrix

| Symptom | Likely cause | Diagnosis | Fix |
|---|---|---|---|
| `ModuleNotFoundError` | Dependencies not installed in active interpreter | `which python`, `pip list` | Activate `.venv`, `pip install -r requirements.txt` |
| `401` / `403` from Gemini | Missing, invalid, or revoked key | Check `GEMINI_API_KEY` presence; test a minimal API call | Put a valid key in `.env`; rotate if exposed |
| `429` / `insufficient_quota` | Free-tier rate limit or exhausted quota | Read provider error body | Wait, reduce calls, or use a paid/quota-enabled key |
| `404` model not found | Model alias retired or unavailable to account | `client.models.list()` or provider docs | Change `model` in `tech_support_agent.py:20` |
| `RuntimeError: could not open faiss_index/index.faiss` | Index missing/corrupt | `ls faiss_index` | Run `build_knowledge_base.py` |
| `no such table: tickets` / `vpn_user_access` | DB not initialized or wrong DB path | `sqlite3 support_demo.db ".tables"` | Run `init_db.py` |
| `sqlite3.IntegrityError: UNIQUE constraint failed: tickets.ticket_id` | Six-digit ticket ID collision | Inspect error and row | Add retry/unique ID generation (not implemented) |
| `Recursion limit ... reached` | Runaway tool loop | Inspect tool-call history | Raise/lower `recursion_limit` or fix prompt/model behavior |
| `EOFError` | Ctrl-D at the `input()` prompt | Reproduce | Handle EOF in CLI (not implemented) |
| `KeyboardInterrupt` | Ctrl-C | Reproduce | Handle cancellation (not implemented) |
| `400 ... missing a thought_signature` | Switched chat to OpenAI-compatible `ChatOpenAI` with Gemini 3 | Inspect LLM class | Use native `ChatGoogleGenerativeAI` |
| `pickle.UnpicklingError` / unsafe load error | Corrupt or untrusted `index.pkl` | Inspect index directory | Rebuild index from trusted PDF |
| `openai.AuthenticationError` despite valid Gemini key | OpenAI SDK using `OPENAI_API_KEY`/`OPENAI_BASE_URL` from shell | Check environment | Use explicit Gemini `api_key`/`base_url` as the code does |
| Empty agent output | Last message is not an AI text message | Inspect `result["messages"]` | Verify graph termination/tool loop |
| Stale index behavior | PDF changed but index not rebuilt | Compare PDF/index timestamps | Re-run `build_knowledge_base.py` |

### 15.2 Introspection recipes

Inspect the final state of one invocation:

```python
from dotenv import load_dotenv
load_dotenv(".env", override=True)
import tech_support_agent as tsa

result = tsa.agent.invoke({"messages": [{"role": "user", "content": "VPN won't connect"}]})
for m in result["messages"]:
    print(type(m).__name__, getattr(m, "tool_calls", None), getattr(m, "content", None))
```

Inspect tool calls and results per turn:

```python
for m in result["messages"]:
    if getattr(m, "tool_calls", None):
        print("CALL", [(tc["name"], tc["args"]) for tc in m.tool_calls])
    elif type(m).__name__ == "ToolMessage":
        print("RESULT", m.content)
```

Inspect the graph:

```python
print(tsa.agent.get_graph().draw_mermaid())
```

Inspect the DB:

```bash
sqlite3 support_demo.db "SELECT ticket_id, employee_name, status, updated_at FROM tickets;"
sqlite3 support_demo.db "SELECT employee_name, status FROM vpn_user_access;"
```

### 15.3 Scripted conversation test

This is the pattern used to verify the agent end-to-end. It avoids the interactive loop and prints tool activity:

```python
from dotenv import load_dotenv
load_dotenv(".env", override=True)
import tech_support_agent as tsa

conversation = []
for user in [
    "Hi, my VPN client won't connect. How do I troubleshoot it?",
    "I'm Bob Smith and it's still not working. Please create a support ticket.",
    "Yes, please check my VPN account status.",
    "It's working now, thanks!",
]:
    conversation.append({"role": "user", "content": user})
    result = tsa.agent.invoke({"messages": conversation})
    conversation = result["messages"]
    print("USER:", user)
    for m in result["messages"][-4:]:
        if getattr(m, "tool_calls", None):
            print("  CALL", [(tc["name"], tc["args"]) for tc in m.tool_calls])
        elif type(m).__name__ == "ToolMessage":
            print("  RESULT", m.content[:200])
        elif type(m).__name__ == "AIMessage":
            print("  AI", m.text[:200])
```

### 15.4 Observability gaps

- No logging configuration; print statements are the only output.
- No request IDs, trace IDs, or correlation IDs.
- No token/cost metrics.
- No latency metrics.
- No tool-call audit log beyond the transient message history.
- No error reporting integration.
- No LangSmith or OpenTelemetry setup.
- No health check or readiness endpoint (no server).

Recommended extension points are listed in [Section 19](#19-extension-points-and-roadmap).

---

## 16. Security

### 16.1 Critical: `.env` is tracked in Git

Verified state:

- `.env` is tracked in the initial commit and remains tracked at `11f7b7e0`.
- The committed `.env` contains entries for `GEMINI_API_KEY` and `OPENAI_API_KEY`.
- A Git remote `origin` is configured; branch `docs` tracks `origin/docs` at `11f7b7e0`, and `main` tracks `origin/main` at `91ffc9e1`.
- There is no root `.gitignore`.
- `.env` permissions are `644` (readable by other local users).

Risk:

- Anyone with access to the repository or its history can read the keys.
- The remote-tracking branch points at the same commit, so the tracked `.env` should be treated as potentially exposed beyond this machine.
- Rotating the keys does not remove them from history; history rewriting or key revocation is required.

Recommended remediation (not performed, because this task was documentation-only):

1. Rotate/revoke both keys at the providers.
2. Add a root `.gitignore` with at least `.env`, `.venv/`, `__pycache__/`, `*.pyc`, `support_demo.db`, and `faiss_index/` as appropriate.
3. Remove `.env` from the Git index without deleting the local file:

   ```bash
   git rm --cached .env
   ```

4. Purge `.env` from history (for example with `git filter-repo`) before any further push; the configured `origin` means the repository has already been shared with a remote.
5. Consider using a secret manager or OS keychain for production.

### 16.2 Dangerous deserialization

`FAISS.load_local(..., allow_dangerous_deserialization=True)` at `tech_support_agent.py:37-39` is required to load the pickled docstore. Pickle deserialization can execute arbitrary code.

Implications:

- Only load `faiss_index/` artifacts produced by a trusted build.
- Do not accept an index directory from an untrusted source.
- In a multi-tenant service, build the index in a controlled environment and verify its provenance.

### 16.3 Prompt injection and authorization

Untrusted inputs that reach the model:

- User chat messages.
- Retrieved PDF text (the Forcepoint guide).
- Tool outputs (ticket IDs, status strings, employee names).

The system prompt says to stay on VPN topics and to follow a workflow, but there is no code-level guardrail. A user or document can attempt to override instructions, induce tool calls, or exfiltrate data through model output. Because the tools mutate local state, prompt injection can have real side effects.

Specific gaps:

- No identity verification: the employee name is self-reported.
- No authorization check on ticket IDs or employee names.
- No confirmation gate in code for reactivation, provisioning, or ticket closure.
- No allowlist/denylist for tool arguments.
- No output sanitization.
- No separation between "read" and "write" tools; `check_vpn_user` both reads and writes.

### 16.4 Tool side effects

| Tool | Side effect | Consent enforcement |
|---|---|---|
| `create_support_ticket` | Inserts a ticket | Prompt asks for name/details; no code check |
| `check_vpn_user` | May set status to `active` | Prompt asks for consent; no code check |
| `update_ticket` | Changes status and appends note | Prompt asks for confirmation; no code check |
| `provision_vpn_user` | Inserts/reactivates a user | Prompt asks for consent; no code check |

The prompt's "only call after..." instructions are not enforceable by the graph. A model error or adversarial prompt can bypass them.

### 16.5 SQL injection

All SQL values are passed as parameters (`?` placeholders) in:

- `create_support_ticket` (`tech_support_agent.py:70-74`)
- `check_vpn_user` (`tech_support_agent.py:92-95`, `108-111`)
- `update_ticket` (`tech_support_agent.py:135`, `145-148`)
- `provision_vpn_user` (`tech_support_agent.py:163-166`, `171-174`, `179-182`)

Table and column names are static. There is no string interpolation of user input into SQL. SQL injection risk is low.

However, parameterization does not provide authorization or data validation. Arbitrary names and ticket IDs are accepted.

### 16.6 PII and data protection

- Employee names, issue descriptions, and ticket notes are stored in plaintext SQLite.
- No encryption at rest.
- No retention policy or deletion workflow.
- No data classification or masking.
- The database file is mode `644`.
- Conversation history is in process memory and is not persisted by the app, but terminal scrollback/logs may capture it.
- Free-tier provider policies may allow prompt data to be used for product improvement; verify the provider's terms for the data you send.

### 16.7 Repository and supply-chain hygiene

- `.venv/` is tracked (16,441 files), which bloats the repository and makes dependency provenance harder to audit.
- `__pycache__/` and `.pyc` files are tracked.
- No root `.gitignore`.
- No dependency lockfile with hashes.
- `requirements.txt` pins versions but not hashes.
- `langchain-community` is deprecated/sunset; plan migration.
- The PDF and FAISS index are binary artifacts tracked in Git; changes create large diffs.

### 16.8 Rate limiting and denial of service

- The CLI is local and single-user, so network DoS is limited.
- There is no per-user or per-session rate limit.
- Free-tier provider limits are the only backpressure.
- A runaway tool loop can consume quota until the recursion limit (10,007) or provider limit is reached.
- The CLI has no cancellation/timeout handling beyond Ctrl-C.

### 16.9 Security checklist for productionization

- [ ] Remove `.env` from Git and rotate keys.
- [ ] Add `.gitignore`; stop tracking `.venv`, `__pycache__`, DB, and index artifacts.
- [ ] Add authentication and authorization.
- [ ] Verify employee identity independently of self-reported names.
- [ ] Add human approval for write tools.
- [ ] Add input/output guardrails and prompt-injection defenses.
- [ ] Encrypt or restrict access to SQLite/PII.
- [ ] Add audit logging for every tool call.
- [ ] Add rate limiting and timeouts.
- [ ] Pin dependencies with hashes and scan them.
- [ ] Replace pickle-based index loading with a safer format if possible.
- [ ] Review provider data-retention terms.

---

## 17. Testing Strategy and Verification

### 17.1 Current automated test coverage

❌ **None.** There are no test files, test configuration, fixtures, or CI workflows in the repository.

### 17.2 Manual verification performed

| Case | Method | Result |
|---|---|---|
| Source compiles | `py_compile` on all three scripts | ✅ Passed |
| Module imports with index present | `import tech_support_agent` | ✅ Passed |
| Graph structure | `agent.get_graph().draw_mermaid()` | ✅ Two nodes, expected edges |
| Tool schemas | `t.tool.name`, `t.args` introspection | ✅ Five tools, expected args |
| FAISS stats | `index.ntotal`, `index.d` | ✅ 59 vectors, 3072 dims |
| KB retrieval | End-to-end turn 1 | ✅ Returned troubleshooting text |
| Ticket creation | End-to-end turn 2 | ✅ Inserted `T-587103` |
| Inactive reactivation | End-to-end turn 3 | ✅ Bob `inactive → active`, `was_reactivated=True` |
| Ticket closure | End-to-end turn 4 | ✅ `T-587103` closed, note appended |
| Active user lookup | Direct tool call on temp DB | ✅ `was_reactivated=False` |
| Unknown user lookup | Direct tool call on temp DB | ✅ Not-found string |
| Provision new user | Direct tool call on temp DB | ✅ `user_already_existed=False` |
| Provision existing user | Direct tool call on temp DB | ✅ `user_already_existed=True` |
| Invalid ticket status | Direct tool call on temp DB | ✅ Error string |
| Missing ticket | Direct tool call on temp DB | ✅ Error string |
| `init_db.py` fresh run | Temp DB | ✅ Tables + seed users |
| `init_db.py` rerun | Temp DB | ⚠️ Does not reset statuses/tickets |
| Off-topic refusal | Not exhaustively tested | ⚠️ Prompt-only behavior |
| Ticket ID collision | Not tested | ❌ No handling |
| Concurrent DB writers | Not tested | ❌ No handling |
| Provider outage/rate limit | Not tested | ❌ No handling |

### 17.3 Suggested test strategy (not implemented)

**Unit tests for tools**

- Use a temporary SQLite file per test.
- Monkeypatch `tech_support_agent.DB_PATH` to the temp file, or refactor tools to accept a connection/path.
- Test:
  - ticket insertion and field values
  - duplicate ticket ID behavior (mock `random.choices`)
  - inactive → active reactivation
  - not-found return string
  - provisioning new/existing
  - invalid status, missing ticket
  - SQL injection strings are stored literally, not executed
  - timestamp formats

**Graph tests**

- Use a fake LLM that returns scripted `AIMessage` objects with tool calls.
- Assert routing: tool call → `tools`; no tool call → END.
- Assert ToolNode returns `ToolMessage` with matching IDs.
- Assert tool exceptions propagate (or add a handler and test it).
- Assert recursion limit behavior with a model that always calls a tool.

**Integration tests**

- Mock the Gemini client or use a recorded cassette.
- Avoid live free-tier calls in CI due to quotas and nondeterminism.
- Test the full four-turn flow against a temp DB and a small FAISS fixture.

**Repository tests**

- Add a test that asserts `.env` is not tracked.
- Add a test that `requirements.txt` and `pyproject.toml` agree, or remove the duplicate metadata.
- Add a test that the index dimension matches the embedding model.

### 17.4 Why tests are especially important here

The workflow policy lives in a prompt, not in code. Model behavior can drift with model updates, temperature/sampling changes, or provider changes. Tests should focus on deterministic code (tools, DB, routing) and use scripted model outputs for graph behavior, rather than asserting free-form prose.

---

## 18. Limitations and Known Issues

### 18.1 Critical / security

| # | Issue | Evidence | Impact | Suggested fix |
|---:|---|---|---|---|
| 1 | `.env` tracked in Git | `git ls-files .env`; `git show HEAD:.env` | Secret exposure in history | Remove from index, rotate keys, purge history |
| 2 | `.venv` tracked | 16,441 tracked files | Repo bloat, supply-chain noise | `git rm -r --cached .venv`, add `.gitignore` |
| 3 | No root `.gitignore` | `ls .gitignore` → none | Accidental commits of secrets/artifacts | Add one |
| 4 | `index.pkl` loaded with `allow_dangerous_deserialization=True` | `tech_support_agent.py:37-39` | Arbitrary code execution from untrusted index | Trusted build pipeline; safer format |
| 5 | Prompt-only authorization | `tech_support_agent.py:199-247` | Model can bypass consent/workflow | Code-level approval gates |

### 18.2 Correctness / behavior

| # | Issue | Evidence | Impact | Suggested fix |
|---:|---|---|---|---|
| 6 | `init_db.py` does not reset despite docstring | `init_db.py:3-5` vs `40-44`; temp DB test | Bob stays active; tickets persist | Fix docstring or implement reset |
| 7 | Ticket ID collision unhandled | `tech_support_agent.py:67`, PK schema | `IntegrityError` crashes turn | Retry loop or UUID |
| 8 | Timestamp formats inconsistent | create uses ISO; update uses `%Y-%m-%d %H:%M:%S` | Harder parsing/sorting | Standardize on ISO 8601 UTC |
| 9 | `updated_at` NULL on creation | `tech_support_agent.py:70-74` | Incomplete audit data | Set at insert |
| 10 | `check_vpn_user` writes during a "check" | `tech_support_agent.py:107-114` | Unexpected reactivation | Separate check/reactivate tools |
| 11 | `provision_vpn_user` reactivates existing users | `tech_support_agent.py:169-177` | "Provision" can silently change access | Separate create vs reactivate semantics |
| 12 | No case/whitespace normalization | SQLite `BINARY` collation; exact `=` | "bob smith" treated as not found | Normalize names or use `COLLATE NOCASE` |
| 13 | Status list duplicated | Prompt, docstring, `valid_statuses` | Drift risk | Single source of truth |
| 14 | No status `CHECK` constraints | Schema | Direct SQL can violate invariants | Add CHECK constraints |
| 15 | No FK between tickets and VPN users | Schema | Orphan/mismatched names | Add FK or explicit mapping |
| 16 | No transaction across multi-tool workflows | Each tool commits | Partial state on failure | Orchestrate transaction/compensation |
| 17 | No ticket note table | Description append | Unstructured, grows unbounded | Separate `ticket_notes` table |
| 18 | No conversation truncation | CLI appends forever | Context/quota exhaustion | Summarize/trim history |
| 19 | `main.py` empty | 0 bytes | Running it does nothing | Remove or implement entry point |
| 20 | Relative FAISS/PDF paths | `tech_support_agent.py:38`, `build_knowledge_base.py:13,36` | Breaks outside project root | Resolve via `__file__` or config |

### 18.3 Operational / maintainability

| # | Issue | Evidence | Impact | Suggested fix |
|---:|---|---|---|---|
| 21 | No error handling in CLI | `tech_support_agent.py:268-278` | Any error exits process | Catch, log, continue |
| 22 | No connection `try/finally` | All SQLite tools | Potential leaked connections | Context managers |
| 23 | No logging/tracing/metrics | No logging code | Opaque failures | Structured logging + tracing |
| 24 | No tests/CI | Inventory | Regressions undetected | Add pytest + CI |
| 25 | No DB migrations | `init_db.py` only | Schema evolution manual | Alembic or versioned SQL |
| 26 | No index versioning | Build script | Stale/incompatible index | Version metadata + rebuild check |
| 27 | `langchain-community` deprecated | Import warning | Future breakage | Migrate to standalone packages |
| 28 | `pyproject.toml` inconsistent | Empty deps; `>=3.9` vs actual `>=3.10` | Confusing installs | Align metadata |
| 29 | CRLF in `tech_support_agent.py` | `file` inspection | Diff noise | Normalize to LF |
| 30 | Recursion limit 10,007 | LangGraph default | Runaway cost/latency | Set explicit lower limit |
| 31 | ToolNode only handles `ToolInvocationError` | Library source | DB errors abort graph | Add tool wrappers/handlers |
| 32 | No streaming | `invoke` only | Poor UX for long calls | Use `stream`/`astream` |
| 33 | No timeouts/retries configured | LLM construction | Hangs/transient failures | Set explicit policies |
| 34 | Free-tier model churn | Hardcoded model | 404/quota changes | Config + fallback |

### 18.4 Data / content

| # | Issue | Evidence | Impact | Suggested fix |
|---:|---|---|---|---|
| 35 | PDF is Forcepoint, not Acme | PDF metadata; 135 Forcepoint, 0 Acme | Branding/trust mismatch | Replace PDF or update prompt |
| 36 | No citations/page metadata | Retriever tool returns text only | Users cannot verify source | Return artifacts/metadata |
| 37 | No relevance threshold | `k=4` fixed | Irrelevant context injected | Score threshold/reranker |
| 38 | No PII protections | Plaintext DB | Privacy/compliance risk | Encryption/access control |
| 39 | Seed data is demo-only | `init_db.py:32-35` | Not production data | Real directory integration |

---

## 19. Extension Points and Roadmap

Prioritized for a developer taking ownership.

### 19.1 P0 — Security and repository hygiene

1. **Remove secrets from Git.**
   - Add `.gitignore` with `.env`, `.venv/`, `__pycache__/`, `*.pyc`, `support_demo.db`, `faiss_index/`.
   - `git rm --cached .env`.
   - Rotate `GEMINI_API_KEY` and `OPENAI_API_KEY`.
   - Purge history; the configured `origin` means the repository has been shared with a remote.

2. **Stop tracking `.venv` and bytecode.**
   - `git rm -r --cached .venv __pycache__`.
   - This reduces the tracked file count from 16,462 to roughly 21 non-`.venv` files (fewer if tracked bytecode is also removed).

3. **Restrict file permissions.**
   - `chmod 600 .env support_demo.db`.

### 19.2 P1 — Correctness and reliability

1. **Add a checkpointer.**
   - Use `langgraph-checkpoint-sqlite` or a memory saver for development.
   - Pass `config={"configurable": {"thread_id": ...}}` to `invoke`.
   - Replace the manual CLI `conversation` list with checkpointed state.

2. **Add code-level workflow gates.**
   - Separate `check_vpn_user` (read-only) from `reactivate_vpn_user` (write).
   - Require explicit user confirmation before write tools.
   - Consider `interrupt_before=["tools"]` for human-in-the-loop.

3. **Fix ticket IDs and timestamps.**
   - Use UUIDs or a retry loop for collisions.
   - Standardize timestamps on ISO 8601 UTC.
   - Set `updated_at` on insert.

4. **Add error handling.**
   - Wrap tool DB operations in `try/except` and return structured error strings.
   - Catch provider exceptions in the CLI and continue/retry.
   - Add timeouts and retry/backoff policies.

5. **Normalize names.**
   - Trim, case-fold, or use a directory ID instead of free-text names.
   - Add a `CHECK` constraint for statuses and a foreign key or mapping table.

### 19.3 P2 — Product capabilities

1. **HTTP API.**
   - FastAPI/Flask endpoint with request validation.
   - Authentication and per-user authorization.
   - Session/thread IDs mapped to checkpoints.

2. **Human-in-the-loop approvals.**
   - LangGraph interrupts before write tools.
   - UI/CLI approval flow with audit logging.

3. **Streaming.**
   - Use `agent.stream`/`astream` and stream tokens/tool events to the client.

4. **Better RAG.**
   - Return `(content, artifacts)` from the retriever tool to expose page numbers.
   - Add relevance thresholds, reranking, metadata filters.
   - Version the index and record the embedding model.

5. **Multi-agent decomposition.**
   - Router/classifier for VPN vs non-VPN.
   - Specialized agents for troubleshooting, ticketing, and access management.
   - Subgraphs for deterministic workflows.

### 19.4 P3 — Operations

1. **Tests and CI.**
   - Unit tests for tools with temp DBs.
   - Graph tests with fake LLMs.
   - Contract tests for provider mocks.
   - CI for lint, type-check, tests, and secret scanning.

2. **Observability.**
   - Structured logs with request/tool/ticket IDs.
   - LangSmith/OpenTelemetry tracing.
   - Metrics: latency, token usage, tool success/failure, rate-limit errors.

3. **Deployment.**
   - Dockerfile and pinned base image.
   - Health/readiness endpoints if serving HTTP.
   - Secrets via environment/secret manager, not `.env` in the image.

4. **Data management.**
   - Migrations for SQLite or move to PostgreSQL.
   - Retention/deletion policies.
   - Backups for tickets.

### 19.5 P4 — Configuration and portability

1. **Centralize configuration.**
   - `pydantic-settings` model for model names, paths, `k`, chunk sizes, timeouts.
   - Environment-specific configs.

2. **Provider abstraction.**
   - Keep the native Gemini path for thought signatures, but define an interface for chat/embeddings.
   - Add fallback model/provider logic.

3. **Path resolution.**
   - Resolve `faiss_index` and PDF paths relative to `__file__`, matching `DB_PATH`.

---

## 20. Appendices

### Appendix A — Line reference map

#### `tech_support_agent.py`

| Lines | Block |
|---:|---|
| 1-3 | Imports, `load_dotenv(override=True)` |
| 5-7 | `Path`, `DB_PATH` |
| 9-12 | Gemini base URL and API key |
| 14-23 | Native Gemini LLM construction |
| 25-40 | Embeddings, FAISS load, retriever |
| 42-49 | `search_vpn_knowledge_base` tool |
| 51-56 | SQLite/tool imports |
| 58-81 | `create_support_ticket` |
| 84-120 | `check_vpn_user` |
| 123-152 | `update_ticket` |
| 155-186 | `provision_vpn_user` |
| 189-191 | Tool list and `bind_tools` |
| 193-194 | `MessagesState` import |
| 196-197 | `SystemMessage` import |
| 199-247 | `SYSTEM_PROMPT` |
| 250-253 | `chatbot` node |
| 256-258 | Graph imports |
| 260-266 | Graph construction and compile |
| 268-278 | CLI loop |

#### `build_knowledge_base.py`

| Lines | Block |
|---:|---|
| 1-3 | Imports, `load_dotenv` |
| 5-8 | Gemini config |
| 10-14 | PDF load |
| 16-20 | Text splitting |
| 22-33 | Embeddings and FAISS build |
| 35-37 | Save and print |

#### `init_db.py`

| Lines | Block |
|---:|---|
| 1-6 | Docstring |
| 8-11 | Imports, `DB_PATH` |
| 13-28 | `SCHEMA` DDL |
| 30-35 | `SEED_USERS` |
| 38-47 | `main()` |
| 50-51 | `__main__` guard |

#### Other files

| File | Lines / size | Block |
|---|---:|---|
| `requirements.txt` | 9 | Dependency pins |
| `pyproject.toml` | 5 | Project metadata |
| `main.py` | 0 bytes | Empty |
| `.gitattributes` | 2 | LF normalization |
| `.env` | 2 variables | Secret config (values not shown) |

### Appendix B — Verified commands and sanitized outputs

```bash
# Compile
.venv/bin/python -m py_compile tech_support_agent.py build_knowledge_base.py init_db.py
# exit 0

# Build index
.venv/bin/python build_knowledge_base.py
# Knowledge base created from 28 pages, 59 chunks.

# Graph structure
.venv/bin/python -c "import tech_support_agent as tsa; print(tsa.agent.get_graph().draw_mermaid())"
# flowchart with chatbot, tools, conditional edges

# FAISS stats
.venv/bin/python -c "import tech_support_agent as tsa; print(tsa.vectorstore.index.ntotal, tsa.vectorstore.index.d)"
# 59 3072

# DB state
sqlite3 support_demo.db "SELECT ticket_id, employee_name, status FROM tickets;"
# T-587103|Bob Smith|closed
sqlite3 support_demo.db "SELECT employee_name, status FROM vpn_user_access;"
# Alice Johnson|active
# Bob Smith|active
```

### Appendix C — Glossary

| Term | Meaning |
|---|---|
| **LangGraph** | Graph orchestration library for stateful LLM workflows. |
| **StateGraph** | Builder for a graph over a typed state schema. |
| **`MessagesState`** | Built-in state schema with a single `messages` list and `add_messages` reducer. |
| **Reducer** | Function that merges new state writes into existing state. |
| **`ToolNode`** | Prebuilt LangGraph node that executes tool calls from an AI message. |
| **`tools_condition`** | Prebuilt router: tools if the last AI message has tool calls, otherwise end. |
| **Checkpointer** | LangGraph persistence component for saving/resuming graph state. |
| **Thought signature** | Gemini 3 metadata attached to function calls that must be preserved across tool turns. |
| **RAG** | Retrieval-augmented generation: retrieve documents, then pass them to the LLM. |
| **FAISS** | Local vector-similarity library used here via `langchain-community`. |
| **`IndexFlatL2`** | Exact L2-distance FAISS index used by this project. |
| **Docstore** | Pickled mapping from FAISS vector IDs to LangChain `Document` objects. |
| **`allow_dangerous_deserialization`** | Flag permitting pickle loading; required for this FAISS docstore and risky for untrusted files. |

### Appendix D: Mermaid verification

- All diagrams use standard Mermaid syntax (`flowchart`, `sequenceDiagram`, `erDiagram`).
- Node IDs are alphanumeric/underscore; labels with spaces are quoted.
- Sequence messages avoid semicolons and unescaped colons in a way that would terminate statements.
- ER attributes use valid identifiers and `PK` markers.
- No Mermaid renderer (`mmdc`) is installed in the repository. All 10 diagrams were extracted and rendered successfully with `@mermaid-js/mermaid-cli@12.0.0` using the locally installed Google Chrome, in a temporary directory outside the repository. The rendered SVGs were non-empty; this verifies Mermaid syntax, not semantic correctness.
- If a renderer is added, render each fenced `mermaid` block in CI to catch syntax regressions.

### Appendix E — Documentation coverage matrix

| Area | Covered | Where |
|---|---|---|
| Repository inventory | ✅ | Section 3 |
| Architecture | ✅ | Section 4 |
| Startup/import flow | ✅ | Section 5.1 |
| Per-turn request trace | ✅ | Sections 5.2-5.6 |
| Every top-level block in `tech_support_agent.py` | ✅ | Section 6 |
| Every function in `tech_support_agent.py` | ✅ | Sections 6.6-6.9, 6.13 |
| Graph construction and routing | ✅ | Sections 6.14, 10 |
| State/reducer semantics | ✅ | Section 10.1 |
| LLM/provider integration | ✅ | Section 11 |
| Tool schemas and side effects | ✅ | Section 12 |
| `build_knowledge_base.py` | ✅ | Section 7 |
| `init_db.py` | ✅ | Section 8 |
| Database schema and data | ✅ | Section 9 |
| Configuration and env vars | ✅ | Section 13 |
| Setup/run/reset | ✅ | Section 14 |
| Debugging/failure modes | ✅ | Section 15 |
| Security | ✅ | Section 16 |
| Testing/verification | ✅ | Section 17 |
| Limitations | ✅ | Section 18 |
| Extension points | ✅ | Section 19 |
| Git/repo state | ✅ | Sections 3.4, 16.1 |
| Secrets exposure | ✅ (without values) | Section 16.1 |

### Appendix F — Documentation limitations

1. **Dynamic model behavior.** Tool selection, wording, and latency depend on Gemini and can change without code changes.
2. **Free-tier variability.** Quotas, model aliases, and data-use policies are provider-side and may change.
3. **No automated tests.** Verification was manual/scripted; no coverage metrics exist.
4. **Untested edge cases.** Ticket ID collision, concurrent writers, provider outages, and exhaustive off-topic refusal were not exercised.
5. **Working tree vs. commit.** The guide describes `11f7b7e0` plus the current uncommitted corrections to `docs/PROJECT_GUIDE.md`; it is not a description of the initial commit `65667311`.
6. **No secret inspection.** `.env` values were intentionally not printed; only variable names and Git tracking status are documented.
7. **Third-party internals.** Library behavior is described only where it affects this project; not every dependency line was audited.
8. **Mermaid rendering.** All 10 diagrams rendered successfully with Mermaid CLI 12.0.0 outside the repository; no renderer is installed in the repo. Rendering verifies syntax, not semantic accuracy.

---

*End of guide.*
