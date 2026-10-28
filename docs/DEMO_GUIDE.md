# Demo Guide: LangGraph VPN Support Agent

**Purpose:** A practical runbook for a 10–15 minute demo, with 15–30 minutes of preparation.

**Verified against:** the source at commit `439eb0dd` on 2026-10-28 (the application code is unchanged from `11f7b7e0`). Code line numbers, dependency versions, the FAISS index, the PDF, and the live database were checked separately. Re-check the database state before presenting; it is not guaranteed to stay in its seed state.

**Verification basis:** the end-to-end tool flow was previously exercised with Bob Smith and ticket `T-587103` (created, reactivated, closed). This guide does not claim an exact transcript: Gemini wording, ticket IDs, and the current database state can vary.

**This is not the full technical guide.** For deep implementation detail, use `docs/PROJECT_GUIDE.md`. This file is optimized for rehearsal, delivery, and answering questions.

> **Do not show or paste `.env` on screen.** The repository tracks `.env` in Git, and the keys should be treated as exposed. Use it only to start the agent.

---

## 30-Minute Preparation Plan

| Time | Do this |
|---:|---|
| 0–5 min | Read sections 1, 2, and 9. Memorize the three-sentence summary. |
| 5–15 min | Rehearse the four-turn script in section 4 against the running agent. |
| 15–25 min | Read sections 3, 5, and 7. Open the line ranges in your editor. |
| 25–30 min | Run the preflight checklist in section 8 and decide whether to use the shared DB or a disposable copy. |

**Recommended reading order:** 1 → 2 → 4 → 5 → 3 → 7 → 8 → 9.

---

## 1. Project in 60 Seconds

### The one-sentence version

A local command-line IT-support agent that answers VPN questions from a PDF knowledge base and can create support tickets, check VPN access, reactivate inactive users, and close tickets.

### The problem it solves

VPN support is repetitive:

- Employees ask the same setup and troubleshooting questions.
- The answers live in a long PDF guide.
- Tickets and VPN access state live in a separate local database.
- A support agent must decide whether to **answer from documentation** or **take an action** such as creating a ticket.

This project demonstrates that full loop in one small LangGraph application.

### What it actually does

1. **RAG over a VPN guide.** The PDF is split into 59 chunks, embedded with Gemini embeddings, and stored in a local FAISS index. A query returns the top 4 chunks.
2. **Tool calling.** Gemini can call five tools:
   - `search_vpn_knowledge_base`
   - `create_support_ticket`
   - `check_vpn_user`
   - `update_ticket`
   - `provision_vpn_user`
3. **LangGraph ReAct loop.** A `chatbot` node calls Gemini. If Gemini returns tool calls, a `tools` node executes them and sends the results back to the model.
4. **SQLite persistence.** Tickets and VPN access status are stored in `support_demo.db`.
5. **CLI chat.** The terminal loop keeps conversation history in memory only.

### Technologies used

| Layer | Technology |
|---|---|
| Language | Python 3.12.15 |
| Agent orchestration | LangGraph 1.2.9 |
| LLM framework | LangChain 1.3.14 |
| Chat model | Gemini `gemini-3.6-flash` via native `ChatGoogleGenerativeAI` |
| Embeddings | Gemini `gemini-embedding-2` via the OpenAI-compatible endpoint |
| Vector search | FAISS (`IndexFlatL2`, 59 vectors, 3072 dimensions) |
| Persistence | SQLite (`support_demo.db`) |
| Configuration | `python-dotenv` and `.env` |
| UI | Terminal / CLI |

### What is implemented vs. not implemented

| Implemented | Not implemented |
|---|---|
| RAG over the VPN PDF | HTTP/REST API |
| Five tools (four write to SQLite) | Authentication or authorization |
| Single-agent ReAct loop | Multi-user sessions |
| Local SQLite persistence | LangGraph checkpointer / durable chat |
| CLI conversation history | Streaming responses |
| Local FAISS index | Project tests or CI configuration |
| Prompt-driven workflow | Logging, tracing, metrics |
| Ticket/VPN tool flow (verified in a prior run) | Production deployment setup |

### Three sentences to memorize

1. **“It retrieves before it acts.”** The model is instructed to search the VPN guide first.
2. **“The model chooses tools; LangGraph routes and executes them.”** The graph is the control plane.
3. **“It is a single-agent demo, not a production system.”** No auth, no durable chat, no project tests, and workflow rules live in the prompt.

---

## 2. End-to-End Flow

### What happens when a user sends a message

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant CLI as CLI loop
    participant G as LangGraph
    participant C as chatbot node
    participant L as Gemini
    participant T as ToolNode
    participant R as FAISS
    participant D as SQLite

    U->>CLI: types a message
    CLI->>G: invoke({"messages": conversation})
    G->>C: state with message history
    C->>L: system prompt + history + tool schemas
    L-->>C: AIMessage (maybe tool_calls)
    alt AIMessage has tool_calls
        G->>T: tools_condition routes to tools
        alt knowledge base tool
            T->>R: similarity search, top 4
            R-->>T: document text
        else SQLite tool
            T->>D: SELECT / INSERT / UPDATE
            D-->>T: result
        end
        T-->>G: ToolMessage
        G->>C: history + tool result
        C->>L: ask the model again
        L-->>C: final AIMessage
    end
    C-->>G: AIMessage
    G-->>CLI: final state
    CLI-->>U: print final .text
```

The retriever first embeds the query with Gemini (`gemini-embedding-2`) and then searches FAISS. The diagram groups that embedding call under the FAISS step to keep the picture simple.

### Step by step, with exact code locations

1. **Read input.** `input("You: ")` at `tech_support_agent.py:272`.
2. **Check for exit.** `quit` or `exit` at line 273. Spaces are not stripped, so `" quit "` is treated as normal text.
3. **Append the user message.** A plain dict `{"role": "user", "content": user_input}` is appended at line 275.
4. **Invoke the graph.** `agent.invoke({"messages": conversation})` at line 276. No `thread_id`, no checkpointer, no config.
5. **Normalize state.** `MessagesState` uses `add_messages`, which converts the dict into a `HumanMessage`, assigns IDs, and merges by message ID.
6. **Call the model.** The `chatbot` node at lines 250–253 prepends the system prompt and calls `llm_with_tools.invoke(messages)`.
7. **Route.** `tools_condition` at line 264 checks the last AI message. If it has `tool_calls`, the graph goes to `tools`; otherwise it ends.
8. **Execute tools.** `ToolNode(tools=tools)` at line 262 runs every tool call and returns one `ToolMessage` per call. For the knowledge-base tool, the retriever first embeds the query with Gemini, then searches FAISS.
9. **Loop back.** The `tools → chatbot` edge at line 265 sends the tool result back to the model. The model can call another tool or produce the final answer.
10. **Return to CLI.** The CLI replaces `conversation` with `result["messages"]` at line 277 and prints `conversation[-1].text` at line 278.

### State changes in one turn

| Stage | What is in state |
|---|---|
| Before `invoke` | The CLI’s `conversation` list, ending with the new user message |
| After `add_messages` | Normalized LangChain message objects with IDs |
| After `chatbot` | The previous messages plus one `AIMessage` |
| After `tools` | The previous messages plus one `ToolMessage` per tool call |
| After the loop | The previous messages plus the final `AIMessage` |
| Back in CLI | The full merged message list; only the last `.text` is printed |

### One important nuance

The system prompt is **not stored in state**. It is prepended fresh on every `chatbot` call. Conversation history is only in the CLI process; restarting the program loses it. SQLite data and the FAISS index persist.

---

## 3. Important Code Walkthrough

### File map

| File | Lines | What to know |
|---|---:|---|
| `tech_support_agent.py` | 278 | LLM, embeddings, FAISS, tools, prompt, graph, CLI |
| `build_knowledge_base.py` | 37 | One-off PDF → chunks → embeddings → FAISS build |
| `init_db.py` | 51 | Creates SQLite tables and seeds Alice/Bob |
| `support_demo.db` | — | Tickets and VPN access state |
| `faiss_index/index.faiss` | — | 59 vectors × 3072 dimensions |
| `faiss_index/index.pkl` | — | Pickled docstore / index metadata |
| `vpn_user_guide.pdf` | 28 pages | Forcepoint VPN client guide used as the corpus |
| `.env` | — | `GEMINI_API_KEY` and an unused `OPENAI_API_KEY`; do not display |

### 3.1 Entry point and configuration — `tech_support_agent.py:1-12`

```python
load_dotenv(override=True)

DB_PATH = Path(__file__).resolve().parent / "support_demo.db"

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
```

What to say:

- `.env` is loaded before the LangChain clients are constructed.
- `override=True` means values in `.env` win over shell environment variables.
- `DB_PATH` is resolved from the script file, so the database is stable regardless of the launch directory.
- `GEMINI_BASE_URL` is used by the **embeddings** client, not by the chat client. Chat uses the native Google SDK.

Do not show the actual key. If no usable Gemini/Google key is available, the Gemini client constructor fails at import time.

### 3.2 Main LLM setup — `tech_support_agent.py:19-23`

```python
llm = ChatGoogleGenerativeAI(
    model="gemini-3.6-flash",
    api_key=GEMINI_API_KEY,
    thinking_level="minimal",
)
```

Why these choices:

- **Gemini free tier** keeps the demo free and avoids OpenAI credits.
- **Native `ChatGoogleGenerativeAI`** is required for Gemini 3 tool calls. Gemini 3 sends a “thought signature” with function calls; the OpenAI-compatible chat layer dropped it and produced a `400 Function call is missing a thought_signature` error.
- **`thinking_level="minimal"`** reduces latency. Gemini 3 models can spend time on internal reasoning; minimal thinking made the tool loop practical for a live demo.
- **No `temperature`** is set. The project relies on the model’s defaults. That keeps the demo simple, but output wording varies between runs.

Say: “The chat path is native Gemini, not OpenAI. The OpenAI-compatible endpoint is used only for embeddings.”

### 3.3 RAG setup — `tech_support_agent.py:30-49`

```python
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

kb_tool = create_retriever_tool(
    retriever,
    name="search_vpn_knowledge_base",
    description=(
        "Search Acme Corp's internal VPN user guide for installation steps, "
        "troubleshooting, and configuration details."
    ),
)
```

Why it exists:

- `OpenAIEmbeddings` is being used as a generic OpenAI-compatible client. The class name does not mean OpenAI is called; `base_url` and `api_key` point to Gemini.
- `check_embedding_ctx_length=False` avoids OpenAI-specific tokenization for a non-OpenAI provider.
- `encoding_format="float"` requests plain float vectors.
- `FAISS.load_local` loads the prebuilt index from `faiss_index/`. The path is **relative to the current working directory**, so run the demo from the project root.
- `allow_dangerous_deserialization=True` is required because `index.pkl` is a pickle. Only load a trusted index.
- `k=4` returns the top 4 chunks. There is no relevance threshold or reranker.
- `create_retriever_tool` exposes the retriever as the model-facing tool `search_vpn_knowledge_base`. At query time, the retriever embeds the query with the same Gemini embeddings client, then searches FAISS.

Honest detail: the PDF is a **Forcepoint VPN Client 6.8+ for Windows User Guide**, while the tool description and prompt call it “Acme Corp’s internal VPN user guide.” That is a branding mismatch, not a retrieval bug. In production, replace the PDF or update the prompt.

### 3.4 The five tools — `tech_support_agent.py:58-186`

| Tool | Lines | Behavior | Side effect |
|---|---:|---|---|
| `create_support_ticket` | 58–81 | Inserts a ticket with a random `T-` + 6-digit ID, UTC timestamp, status `open` | Writes to `tickets` |
| `check_vpn_user` | 84–120 | Looks up a user; if inactive, updates to active | Writes only for inactive users |
| `update_ticket` | 123–152 | Validates status, appends a note, sets `updated_at` | Writes to `tickets` |
| `provision_vpn_user` | 155–186 | Inserts a new active user, or forces an existing user active | Writes to `vpn_user_access` |
| `search_vpn_knowledge_base` | 42–49 | Returns joined text of the top 4 FAISS documents | Read-only |

#### `create_support_ticket` — lines 58–81

```python
@tool
def create_support_ticket(employee_name: str, issue_type: str, description: str) -> str:
    ...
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

Explain:

- The function signature becomes the tool schema the model sees.
- The docstring becomes the tool description.
- Values are parameterized (`?`), so the SQL is not string-concatenated.
- The ticket ID is random; a collision is unlikely but not handled.
- `updated_at` stays `NULL` until `update_ticket` is called.

#### `check_vpn_user` — lines 84–120

```python
@tool
def check_vpn_user(employee_name: str) -> str:
    ...
    if row is None:
        return "employee_name=..., status=inactive, was_reactivated=False, ..."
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
    return f"employee_name={employee_name}, status={status}, was_reactivated={was_reactivated}, ..."
```

Explain:

- This is a **read that can become a write**. A “status check” automatically reactivates an inactive user.
- That is a deliberate workflow shortcut, but there is no code-level consent check. The prompt asks the user first; the tool does not enforce it.
- If the name is not found, it returns a normal string; it does not raise.

#### `update_ticket` — lines 123–152

```python
@tool
def update_ticket(ticket_id: str, status: str, description: str) -> str:
    valid_statuses = ["open", "in_progress", "resolved", "closed", "pending"]
    if status.lower() not in valid_statuses:
        return f"Invalid status '{status}'. ..."
    ...
    appended_description = f"{existing_description}\n\n[UPDATE {updated_at}]: {description}"
    cursor.execute(
        "UPDATE tickets SET status = ?, description = ?, updated_at = ? WHERE ticket_id = ?",
        (status.lower(), appended_description, updated_at, ticket_id),
    )
    ...
    return f"Ticket {ticket_id} updated - status: {status.lower()}, note added."
```

Explain:

- The tool validates the status list.
- It appends a timestamped note to the existing description rather than replacing it.
- `updated_at` uses `%Y-%m-%d %H:%M:%S`; `reported_time` uses ISO 8601. Both are UTC, but the formats differ.
- A missing ticket returns an error string; a database error would propagate.

#### `provision_vpn_user` — lines 155–186

```python
@tool
def provision_vpn_user(employee_name: str) -> str:
    ...
    if row is not None:
        cursor.execute(
            "UPDATE vpn_user_access SET status = ? WHERE employee_name = ?",
            ("active", employee_name),
        )
        ...
        return "employee_name=..., status=active, user_already_existed=True"
    cursor.execute(
        "INSERT INTO vpn_user_access (employee_name, status) VALUES (?, ?)",
        (employee_name, "active"),
    )
    ...
    return "employee_name=..., status=active, user_already_existed=False"
```

Explain:

- This is the account-creation path for an employee not found in the VPN system.
- If the user already exists, it forces them active. The tool name says “provision,” but it can also reactivate.
- There is no approval or ticket linkage in code.

### 3.5 Bind tools to the LLM — `tech_support_agent.py:190-191`

```python
tools = [kb_tool, create_support_ticket, check_vpn_user, update_ticket, provision_vpn_user]
llm_with_tools = llm.bind_tools(tools)
```

- `bind_tools` sends the tool schemas with each chat request.
- The model chooses the tool; the code does not enforce a fixed sequence.
- The system prompt guides the order, but the graph will execute whatever tool calls the model emits.

### 3.6 Graph state — `tech_support_agent.py:194`

```python
from langgraph.graph import MessagesState
```

`MessagesState` is a `TypedDict` with one key:

```python
messages: Annotated[list[AnyMessage], add_messages]
```

- `add_messages` appends new messages, converts dicts to message objects, assigns IDs, and merges by ID.
- There are no custom fields for employee ID, ticket ID, or workflow stage. Those live in the message history and the model’s reasoning.

### 3.7 System prompt — `tech_support_agent.py:199-247`

The prompt is the workflow policy. Key rules:

| Lines | Rule |
|---:|---|
| 203–204 | Always search the VPN knowledge base first for setup, troubleshooting, or configuration questions. |
| 205–210 | Collect employee name, issue type, and description before creating a ticket; never invent a name. |
| 211–212 | After creating a ticket, ask whether the user wants a VPN status check. |
| 213–221 | If they agree, call `check_vpn_user` and respond based on active / reactivated / not found. |
| 222–227 | If not found and they agree, call `provision_vpn_user`; if they decline, escalate and keep the ticket open. |
| 228–235 | After asking them to try again, wait for confirmation; close or keep the ticket open based on their response. |
| 237–240 | Never call `update_ticket` in the same turn as `check_vpn_user` or `provision_vpn_user`. |
| 242–245 | Repeat ticket IDs and statuses exactly. |
| 247 | Stay focused on VPN topics. |

Important: these are **prompt instructions**, not code-enforced rules. The graph does not block a model that calls `update_ticket` in the same turn as `check_vpn_user`; `ToolNode` would execute both if the model emitted both.

### 3.8 Chatbot node — `tech_support_agent.py:250-253`

```python
def chatbot(state: MessagesState):
    messages = [SystemMessage(content=SYSTEM_PROMPT)] + state["messages"]
    response = llm_with_tools.invoke(messages)
    return {"messages": [response]}
```

- Prepends a fresh system prompt on every call.
- Sends the full conversation history plus tool schemas.
- Returns one `AIMessage`.
- No retries, timeouts, or exception handling here.

### 3.9 Graph construction — `tech_support_agent.py:260-266`

```python
graph_builder = StateGraph(MessagesState)
graph_builder.add_node("chatbot", chatbot)
graph_builder.add_node("tools", ToolNode(tools=tools))
graph_builder.add_edge(START, "chatbot")
graph_builder.add_conditional_edges("chatbot", tools_condition)
graph_builder.add_edge("tools", "chatbot")
agent = graph_builder.compile()
```

- `chatbot` is the reasoning node.
- `tools` is a prebuilt executor, not a second reasoning agent.
- `tools_condition` routes to `tools` if the last AI message has tool calls; otherwise it ends.
- `tools → chatbot` creates the ReAct loop.
- `compile()` is called without a checkpointer, so there is no durable conversation state.

### 3.10 CLI loop — `tech_support_agent.py:268-278`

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

- `conversation` is a plain in-memory list.
- The user message is appended as a dict; the reducer converts it.
- `agent.invoke` is synchronous.
- `conversation = result["messages"]` keeps the merged history.
- `.text` is used because the native Gemini integration may return content blocks rather than a plain string.
- No exception handling: a provider or database error terminates the process.

### 3.11 How the pieces connect

```text
CLI
  → agent.invoke({"messages": conversation})
  → LangGraph MessagesState
  → chatbot node
  → llm_with_tools (Gemini + 5 tool schemas)
  → tools_condition
  → ToolNode
  → FAISS (RAG) or SQLite (tickets/VPN)
  → ToolMessage back to chatbot
  → final AIMessage
  → CLI prints .text
```

Open these five ranges during the demo:

1. `tech_support_agent.py:19-49` — LLM + RAG
2. `tech_support_agent.py:58-120` — ticket creation + VPN check
3. `tech_support_agent.py:123-186` — ticket update + provisioning
4. `tech_support_agent.py:199-266` — prompt + chatbot + graph
5. `tech_support_agent.py:268-278` — CLI loop

---

## 4. Live Demo Script

### Before you start

Run from the project root:

```bash
cd /Users/pvks/PycharmProjects/langgraph-demo
```

Check the current state without changing it:

```bash
sqlite3 support_demo.db "SELECT employee_name, status FROM vpn_user_access WHERE employee_name IN ('Alice Johnson','Bob Smith') ORDER BY employee_name;"
sqlite3 support_demo.db "SELECT status, COUNT(*) FROM tickets GROUP BY status ORDER BY status;"
```

Alice Johnson and Bob Smith are the fictional demo identities. Avoid displaying other rows on screen.

At verification time (2026-10-28), Alice and Bob were both `active`, and the tickets table had one `open` and one `closed` row. **Do not assume Bob Smith is inactive.** If Bob is active, use Alice for the active path or use the disposable-copy option below for the reactivation branch. If Alice is not active, use the disposable copy and set the desired status on the copy.

Start the agent:

```bash
.venv/bin/python tech_support_agent.py
```

Expected startup:

```text
Agent ready. Type 'quit' to exit.
```

You may also see a `DeprecationWarning` from `langchain-community` before that line. It is harmless; the agent still starts.

### Demo at a glance

| Time | Action | What it proves |
|---:|---|---|
| 1 min | Intro + architecture | You understand the whole system |
| 2 min | KB question | RAG + FAISS + Gemini |
| 2 min | Create ticket | Tool calling + SQLite write |
| 2 min | Check VPN status | Conditional write / active path |
| 1 min | Close ticket | Update + state carry-over |
| 2 min | Open graph code | LangGraph routing / ReAct |
| 2–3 min | Q&A | Limitations and trade-offs |

### The script

#### 0. Intro — say this first

> “This is a small LangGraph agent for VPN support. It has two jobs: answer questions from a VPN guide using RAG, and take actions through tools — create a ticket, check or reactivate VPN access, update the ticket, and provision a new account if needed. The point of the demo is the full loop: user message, model decision, tool call, local data, and final answer.”

Show the architecture diagram from section 2 if you have it on a slide.

#### 1. Knowledge-base question — RAG

**Type:**

```text
My VPN client won't connect. How do I troubleshoot it?
```

**Expected:** The agent calls `search_vpn_knowledge_base` and answers with troubleshooting steps from the guide. The exact wording varies.

**Say:**

> “The model chose the retrieval tool. LangGraph routed the call to `ToolNode`; the retriever embedded the query, FAISS searched 59 vectors and returned the top four chunks; and Gemini wrote the answer from those chunks. That is retrieval-augmented generation: the model is grounding the answer in the PDF rather than relying only on its parameters.”

**Open:** `tech_support_agent.py:30-49`.

**Honest note if asked:** the source PDF is a Forcepoint guide, while the prompt calls it Acme’s internal guide. The retrieval works; the branding should be aligned in a real deployment.

#### 2. Create a ticket — tool call + SQLite

**Type:**

```text
I'm Alice Johnson. My VPN client still won't connect after those steps. Please create a support ticket for the VPN connection failure.
```

**Expected:** The agent calls `create_support_ticket`, returns a ticket ID such as `T-123456`, status `open`, and asks whether you want a VPN status check.

**Say:**

> “The model now chooses a different tool. The tool schema comes from the Python function signature and docstring. The insert is parameterized, the ticket ID is `T-` plus six random digits, and the timestamp is UTC. The tool writes to SQLite and returns the ID; the model is instructed to repeat that exact ID.”

**Open:** `tech_support_agent.py:58-81`.

If the model asks for the issue type or a description, answer:

```text
The issue type is VPN connection failure. The VPN client won't connect after the troubleshooting steps.
```

If it does not create the ticket, say:

```text
Please create the support ticket now.
```

#### 3. Check VPN status — active path

**Type:**

```text
Yes, please check my VPN account status.
```

**Expected:** The agent calls `check_vpn_user` for Alice. At verification time Alice was active, so the tool returned `status=active` and `was_reactivated=False`. If Alice is inactive when you present, the same turn will reactivate her and return `was_reactivated=True`; explain that instead. In either case, the agent should ask her to try connecting again.

**Say:**

> “This tool is a read that can become a write. If the user is inactive, lines 107–114 update them to active. At verification time Alice is already active, so no write happens here; if she were inactive, this same call would reactivate her. That auto-reactivation is a deliberate workflow shortcut, but in production I would split check and reactivate and require an explicit approval.”

**Open:** `tech_support_agent.py:84-120`.

#### 4. Close the ticket — update + state carry-over

**Type:**

```text
It's working now, thanks!
```

**Expected:** The agent calls `update_ticket` with the ticket ID from the conversation, sets status `closed`, appends an update note, and sets `updated_at`.

**Say:**

> “The model carries the ticket ID from the conversation history. The update tool validates the status, appends a timestamped note, and closes the ticket. This is the full loop: the earlier tool result is now part of the state, and the model uses it in a later turn.”

**Open:** `tech_support_agent.py:123-152`.

#### 5. Close the demo

**Say:**

> “That is the complete flow. It is a single-agent ReAct graph: the model reasons, LangGraph routes, tools act, and the result goes back to the model. It is a demo, not a production system: no authentication, no durable conversation state, no project tests, and the workflow rules are enforced by the prompt rather than by code.”

### Optional: show the reactivation branch safely

The current shared database may have Bob Smith active, so `check_vpn_user` will not reactivate him. **Do not edit the shared database during the demo.** Use a disposable copy instead.

```bash
SAFE_DIR="$(mktemp -d)"
echo "Temporary demo directory: $SAFE_DIR"
cp tech_support_agent.py "$SAFE_DIR/"
cp -R faiss_index "$SAFE_DIR/"
cp support_demo.db "$SAFE_DIR/"

# Change only the copy:
sqlite3 "$SAFE_DIR/support_demo.db" \
  "UPDATE vpn_user_access SET status='inactive' WHERE employee_name='Bob Smith';"

(
  cd "$SAFE_DIR"
  set -a
  source /Users/pvks/PycharmProjects/langgraph-demo/.env
  set +a
  /Users/pvks/PycharmProjects/langgraph-demo/.venv/bin/python tech_support_agent.py
)
```

Then use Bob Smith instead of Alice:

```text
I'm Bob Smith. My VPN client won't connect. Please create a support ticket for the VPN connection failure.
Yes, please check my VPN account status.
It's working now, thanks!
```

Expected: the ticket is created, `check_vpn_user` returns `was_reactivated=True`, the agent says the account was inactive and has been reactivated, and the final turn closes the ticket.

This is a copy outside the repository. The original `support_demo.db` is untouched. The copied script resolves its own `DB_PATH` from the temporary directory and loads `faiss_index` from the current working directory, which is why the command changes into `$SAFE_DIR`. After the demo, remove only that temporary directory; it contains a copy of the demo database.

### Fallback lines

Use these if the model does not follow the expected path:

- Name missing: `My name is Alice Johnson.`
- Issue type missing: `The issue type is VPN connection failure.`
- Ticket not created: `Please create the support ticket now.`
- Status check not offered: `Yes, please check my VPN account status.`
- Ticket ID not repeated: read the ID from the previous answer and say: `Please use ticket <ID>.`
- Model asks for confirmation: answer `Yes, please proceed.`
- Rate limit or timeout: wait, then retry the last message once. If it still fails, switch to the code walkthrough.

### What not to promise

- Do not promise an exact ticket ID; it is random.
- Do not promise exact model wording; Gemini is nondeterministic.
- Do not promise `was_reactivated=True` on the shared DB unless Bob is actually inactive.
- Do not call this multi-agent; it is one reasoning node plus a tool executor.
- Do not call it production-ready; the limitations are real.

---

## 5. LangGraph Explained Simply but Accurately

### The graph in this project

```mermaid
flowchart TD
    START([START]) --> C["chatbot<br/>tech_support_agent.py:250-253"]
    C -->|"tool_calls present"| T["tools<br/>ToolNode, line 262"]
    C -->|"no tool_calls"| END([END])
    T --> C
```

### State

`MessagesState` is the shared state:

```python
messages: Annotated[list[AnyMessage], add_messages]
```

- The only field is `messages`.
- `add_messages` merges new messages into the list.
- It converts plain dicts into LangChain messages.
- It assigns IDs and merges by ID.
- There is no checkpointer, so state does not survive a process restart.

### Nodes

- **`chatbot`** is a normal Python function. It prepends the system prompt, calls Gemini with tools, and returns one `AIMessage`.
- **`tools`** is a prebuilt `ToolNode`. It executes the tool calls from the last AI message and returns `ToolMessage` objects.

### Edges

- `START → chatbot`: every invocation begins with the model.
- `chatbot → tools`: conditional, only when the last AI message has tool calls.
- `chatbot → END`: conditional, when there are no tool calls.
- `tools → chatbot`: after tools run, the model gets the results and decides what to do next.

### Conditional routing

`tools_condition` inspects the last message:

- If it has a non-empty `tool_calls` list, return `"tools"`.
- Otherwise, return `"__end__"`.

That is the entire routing policy. The model decides **whether** to call a tool; the graph decides **where** that decision goes.

### ToolNode

`ToolNode(tools=tools)`:

- Maps each tool call to the matching Python function.
- Executes every tool call in the last AI message.
- Returns one `ToolMessage` per call, with the matching `tool_call_id`.
- The default error handler converts tool-invocation errors into strings, but **re-raises other exceptions**. A SQLite error can therefore terminate the turn.

### The ReAct loop

ReAct means **Reason → Act → Observe**:

1. **Reason:** Gemini reads the system prompt, history, and tool schemas.
2. **Act:** Gemini emits a tool call; LangGraph routes to `ToolNode`.
3. **Observe:** The tool returns a `ToolMessage`.
4. **Repeat:** The model sees the result and either calls another tool or answers.
5. **Stop:** When the model emits no tool calls, the graph ends.

This project is a single-agent ReAct loop. It is **not** a multi-agent system: there is no supervisor, no agent handoff, no subgraph, and no separate “ticket agent” or “VPN agent.” `ToolNode` is an executor, not an agent.

### Why use LangGraph instead of a while loop?

A while loop could implement the same demo. LangGraph adds:

- An explicit state schema and reducer.
- Explicit routing instead of ad-hoc `if` statements.
- A prebuilt tool executor.
- A structure that can later support checkpointing, interrupts, subgraphs, and human approval.

In this project, those advanced features are **not** configured. The graph is deliberately small.

---

## 6. Key Technical Decisions

| Decision | Why | Trade-off |
|---|---|---|
| **Gemini 3.6 Flash** | Free tier, no credit card, fast enough with `thinking_level="minimal"` | Provider rate limits; model aliases can change; provider-specific integration |
| **Native `ChatGoogleGenerativeAI`** | Preserves Gemini 3 thought signatures across tool calls | Less portable than the OpenAI-compatible interface; message handling uses `.text` |
| **Gemini embeddings via `OpenAIEmbeddings`** | Reuses LangChain’s OpenAI-compatible client; no separate embedding abstraction | Class name is misleading; endpoint-specific settings are required |
| **FAISS** | Local, fast, no vector-database server; easy to ship a demo | Static index; no metadata filtering; pickle deserialization risk; rebuild after PDF changes |
| **SQLite** | Local, transactional, easy to inspect with DB Browser | Single-machine; limited concurrency; no migrations; plaintext data |
| **LangGraph** | Explicit state, routing, and tool execution; natural ReAct loop | Extra abstraction for a small demo; no checkpointer here |
| **Prompt-driven workflow** | Fast to iterate; easy to change the support policy | Not code-enforced; the model can deviate or be prompt-injected |
| **CLI** | Fastest way to demo the agent | No API, no auth, no multi-user support, no streaming |

### Why not OpenAI?

The current code uses Gemini’s free tier to avoid paid API usage. An unused `OPENAI_API_KEY` remains in `.env` from an earlier setup, but the current code does not use it.

### Why not a hosted vector database?

For 59 chunks, a local FAISS index is simpler and faster to set up. A hosted vector database would add infrastructure, credentials, and network latency without improving this demo.

### Why not a “real” ticketing system?

The demo’s point is the agent loop, not enterprise integration. SQLite makes the side effects visible and inspectable. A production version would call an ITSM API and add authentication, idempotency, and audit logging.

---

## 7. Likely Audience Questions

### 1. What problem does this solve?

It reduces repetitive VPN support work by combining documentation search with actions: answer from the guide when possible, create a ticket when needed, check access, and update the ticket.

### 2. How does the RAG pipeline work?

The PDF is split with a 1,000-character chunk size and 200-character overlap, producing 59 chunks. Each chunk is embedded with Gemini embeddings and stored in FAISS. At query time, the retriever returns the top 4 chunks, and Gemini answers from that text. One honest caveat: the corpus is a Forcepoint VPN client guide, while the prompt calls it “Acme Corp’s internal VPN user guide.” The retrieval is real; the branding is a demo mismatch.

### 3. Why Gemini?

Free tier, no credit card, and a native LangChain integration. The native integration matters because Gemini 3 tool calls carry thought signatures that the OpenAI-compatible chat layer did not preserve.

### 4. Why FAISS and SQLite instead of hosted services?

The corpus is tiny — 59 vectors — and the data is local demo state. FAISS stores and searches vectors locally, and SQLite is built into Python and easy to inspect. The query embedding still calls Gemini, but there is no hosted vector database or separate account. Hosted services would add infrastructure, credentials, and latency without improving this demo. The trade-off is that both are local, static, and not production-grade.

### 5. Why LangGraph? What does it add over a simple loop?

It gives the demo an explicit state schema, conditional routing, and a prebuilt tool executor. The same behavior could be written as a `while` loop, but LangGraph makes the control flow visible and gives a path to checkpointing, interrupts, and subgraphs later.

### 6. Is this a multi-agent system?

No. There is one reasoning node (`chatbot`) and one tool executor (`ToolNode`). There is no supervisor, no agent handoff, no subgraph, and no separate ticket/VPN agent. “Multi-agent” would mean multiple reasoning agents coordinating; this is a single-agent ReAct loop.

### 7. How does the model decide when to call a tool?

`llm.bind_tools(tools)` sends the tool schemas with each request. Gemini chooses a tool call based on the user message, the system prompt, and the schemas. `tools_condition` then routes to `ToolNode` if the last AI message contains tool calls.

### 8. What happens if the knowledge base cannot resolve the issue?

The prompt tells the model to collect the employee’s name, issue type, and description, then call `create_support_ticket`. The ticket is written to SQLite with status `open`. The prompt then asks the user whether they want a VPN status check.

### 9. Does it remember conversations?

Only within the current CLI process. The `conversation` list is in memory, and the graph is compiled without a checkpointer. Restarting the agent loses the chat history. SQLite tickets and VPN statuses persist.

### 10. Is it production-ready?

No. It lacks authentication, authorization, durable conversation state, project tests, observability, rate limiting, and database migrations. The workflow policy is in the prompt, not enforced in code. The `.env` file is also tracked in Git, which is a security issue.

### 11. How do you prevent the model from inventing a ticket ID?

The prompt tells the model to repeat tool-returned values exactly, and the tool returns the real ID. But this is prompt-level enforcement, not a code-level guarantee. A production system would validate and render tool results separately from the model’s prose.

### 12. What about security and privacy?

Employee names, ticket descriptions, and VPN status are stored in plaintext SQLite. There is no authentication; the employee name is self-reported. User messages, retrieved PDF text, and tool outputs are sent to Gemini. Prompt injection is possible because retrieved text and user input are untrusted and there are no guardrails.

### 13. Why does `check_vpn_user` reactivate a user automatically?

It is a deliberate workflow shortcut: a support agent checking status can immediately restore access. The prompt asks for consent first, but the tool does not enforce it. A production design should separate read-only “check” from write-only “reactivate” and require explicit approval.

### 14. How would you extend this?

Add an HTTP API and authentication, a LangGraph checkpointer with `thread_id`, a real ticket system, a proper database, observability, rate limits, automated tests, and human-in-the-loop approval for write tools. For RAG, add citations, relevance thresholds, reranking, and index versioning.

### 15. What happens on a tool or provider error?

Expected validation cases — invalid ticket status, missing ticket, unknown user — return strings and let the graph continue. Unexpected errors, such as a SQLite `OperationalError` or `IntegrityError`, are re-raised by `ToolNode` and terminate the CLI because there is no application-level exception handling. A provider error in the `chatbot` node also propagates and stops the process. For reference, the installed LangGraph default recursion limit is 10,007; the project does not set a lower step cap.

---

## 8. Demo Checklist and Troubleshooting

### Prerequisites

- macOS/Linux terminal.
- Python 3.12.15 virtual environment at `.venv`.
- `GEMINI_API_KEY` in `.env`.
- Network access to Gemini.
- `faiss_index/index.faiss` and `faiss_index/index.pkl`.
- `support_demo.db` with the `tickets` and `vpn_user_access` tables.

### Preflight checks — non-destructive

```bash
cd /Users/pvks/PycharmProjects/langgraph-demo

test -f .env && echo ".env: OK"
grep -o '^[A-Z_]*=' .env

for f in support_demo.db faiss_index/index.faiss faiss_index/index.pkl vpn_user_guide.pdf; do
  test -f "$f" && echo "OK $f" || echo "MISSING $f"
done

.venv/bin/python - <<'PY'
import langgraph
import langchain_google_genai
import langchain_openai
import langchain_community
import faiss
print("dependencies: OK")
PY

sqlite3 support_demo.db ".tables"
sqlite3 support_demo.db "SELECT employee_name, status FROM vpn_user_access WHERE employee_name IN ('Alice Johnson','Bob Smith') ORDER BY employee_name;"
sqlite3 support_demo.db "SELECT status, COUNT(*) FROM tickets GROUP BY status ORDER BY status;"

.venv/bin/python - <<'PY'
import faiss
index = faiss.read_index("faiss_index/index.faiss")
print(f"faiss: {index.ntotal} vectors, {index.d} dimensions")
PY
```

`grep -o '^[A-Z_]*=' .env` prints only variable names, not values. Do not display `.env` itself. The user query is limited to the two fictional demo identities; avoid printing other rows. The FAISS check reads the local index only and does not call Gemini.

### Start the agent

```bash
.venv/bin/python tech_support_agent.py
```

Do not run `build_knowledge_base.py` before the demo unless the FAISS index is missing. It calls Gemini embeddings and overwrites the index.

Do not run `init_db.py` expecting a reset. Its docstring says “reset the demo data,” but the code uses `CREATE TABLE IF NOT EXISTS` and `INSERT OR IGNORE`; it creates missing tables and seeds missing users, and does **not** reset existing VPN statuses or delete tickets.

### Current database state

At verification time (2026-10-28):

- Alice Johnson and Bob Smith were both `active`.
- The `tickets` table had one `open` and one `closed` row.
- `init_db.py` seeds Bob as `inactive`, but `INSERT OR IGNORE` does not update an existing row. Bob is active in the live DB because a prior demo reactivated him. That is exactly why running `init_db.py` will not reset him.

Re-check before presenting. If Bob is active, use Alice for the active-path demo, or use the disposable copy for the reactivation branch. Do not modify the shared database just to force a branch.

### Likely failures and safe fixes

| Symptom | Likely cause | Safe fix |
|---|---|---|
| `RuntimeError: ... could not open faiss_index/index.faiss` | Running from the wrong directory, or the index is missing | `cd` to the project root. Rebuild only if the index is genuinely missing. |
| `no such table: tickets` / `vpn_user_access` | Database not initialized | Run `.venv/bin/python init_db.py`. It creates missing tables; it does not reset data. |
| `401` / `403` from Gemini | Invalid or missing key | Fix `GEMINI_API_KEY` in `.env`; do not paste the key into the terminal or slides. |
| `429` or quota error | Free-tier rate limit | Wait and retry once. If it persists, switch to the code walkthrough. |
| `404` model not found | Model alias unavailable to the account | Do not debug live. Rehearse with a currently available model before the demo. |
| `sqlite3.OperationalError: database is locked` | DB Browser or another process is writing | Close the other process and retry. |
| `DeprecationWarning` from `langchain-community` | The package is sunsetting; this is an import warning | Ignore it. The agent still starts. |
| `EOFError` | Ctrl-D at the prompt | Restart the agent. |
| `quit` is treated as chat | Leading/trailing spaces | Type exactly `quit` or `exit`. |
| Model asks for a name or issue type | It needs the required tool arguments | Answer with the fallback lines in section 4. |
| Model does not call the expected tool | Model behavior varies | Explicitly ask: “Please create the support ticket now” or “Please check my VPN status.” |
| Ticket ID not repeated | Model paraphrased | Ask it to repeat the exact ID; the tool returned it. |

### Safe recovery

- **Restart the agent** to clear the in-memory conversation. SQLite data remains.
- **Do not delete tickets or reset VPN users during the demo.** If a test row is created, leave it and explain that the demo writes to a local database.
- **Back up before the demo if you want a restore point:**

  ```bash
  BACKUP="support_demo.db.backup-$(date +%Y%m%d-%H%M%S)"
  sqlite3 support_demo.db ".backup '$BACKUP'"
  ```

  This creates a backup in the project root without changing the live database. To restore after the demo, stop the agent and copy the backup back: `cp "$BACKUP" support_demo.db`. That overwrites any changes made during the demo, so do it only after the presentation.
- **If the shared DB is in an unexpected state**, switch to the read-only knowledge-base question and the code walkthrough. Do not run destructive SQL.
- **If the model is slow or rate-limited**, show the graph code and explain the tool flow from the source.

### Do not do these during the demo

- Do not run `DELETE`, `UPDATE`, `DROP`, or `ALTER` SQL against `support_demo.db`.
- Do not run `init_db.py` to “reset” Bob; it will not reset an existing status.
- Do not run `build_knowledge_base.py` unless the index is missing.
- Do not open `.env` on screen.
- Do not display database rows for anyone other than the fictional Alice Johnson and Bob Smith.

---

## 9. Quick Revision Sheet

### Architecture

```text
CLI
  → LangGraph MessagesState
  → chatbot node
  → Gemini + tool schemas
  → tools_condition
  → ToolNode
  → FAISS (knowledge base) or SQLite (tickets / VPN access)
  → ToolMessage
  → chatbot again
  → final AIMessage
  → CLI prints .text
```

### Important files

| File | Role |
|---|---|
| `tech_support_agent.py` | Main application: LLM, RAG, tools, prompt, graph, CLI |
| `build_knowledge_base.py` | Builds the FAISS index from the PDF |
| `init_db.py` | Creates SQLite tables and seeds demo users |
| `support_demo.db` | Tickets and VPN access state |
| `faiss_index/` | 59 vectors × 3072 dimensions |
| `vpn_user_guide.pdf` | 28-page Forcepoint VPN guide |
| `.env` | `GEMINI_API_KEY` plus an unused `OPENAI_API_KEY`; never display |
| `docs/PROJECT_GUIDE.md` | Deep technical reference |

### Five key functions

| Function | Lines | One-line purpose |
|---|---:|---|
| `chatbot` | 250–253 | Prepends the system prompt, calls Gemini with tools, returns an AI message |
| `create_support_ticket` | 58–81 | Inserts a new open ticket with a random ID |
| `check_vpn_user` | 84–120 | Looks up VPN status and reactivates inactive users |
| `update_ticket` | 123–152 | Updates status and appends a timestamped note |
| `provision_vpn_user` | 155–186 | Creates a new active VPN user or reactivates an existing one |

Bonus: `search_vpn_knowledge_base` at lines 42–49 is the RAG tool created by `create_retriever_tool`.

### Execution flow in seven lines

1. User types a message.
2. CLI appends it to `conversation`.
3. `agent.invoke` normalizes state with `add_messages`.
4. `chatbot` sends the system prompt, history, and tool schemas to Gemini.
5. If Gemini emits tool calls, `tools_condition` routes to `ToolNode`.
6. The tool reads/writes FAISS or SQLite and returns a `ToolMessage`.
7. The model sees the result and either calls another tool or answers; the CLI prints `.text`.

### Numbers to remember

- **2** graph nodes: `chatbot`, `tools`
- **5** tools
- **28** PDF pages
- **59** chunks / vectors
- **3072** embedding dimensions
- **4** retrieved chunks per query
- **2** SQLite tables: `tickets`, `vpn_user_access`
- **10,007** default LangGraph recursion limit

### Five talking points

1. **RAG first:** the model is instructed to search the guide before troubleshooting.
2. **Tool calling:** the model chooses actions; LangGraph routes and executes them.
3. **Visible side effects:** tickets and VPN status are rows in SQLite, easy to inspect.
4. **Single-agent ReAct:** one reasoning node, one tool executor, no multi-agent complexity.
5. **Demo, not production:** no auth, no durable chat, no project tests, prompt-only workflow.

### The honest limitations to mention

- No authentication or authorization.
- No LangGraph checkpointer; chat history is in memory only.
- No project tests or CI configuration.
- No structured logging, tracing, or metrics.
- No rate limiting or retry policy.
- Workflow rules live in the prompt, not in code.
- The PDF is a Forcepoint guide, not an Acme-authored document.
- The current demo DB is not pristine; do not reset it during the presentation.
- `.env` is tracked in Git; keys should be rotated and removed from history.

---

*End of demo guide.*
