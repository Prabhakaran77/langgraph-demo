# Demo Script: Building an AI Agent with LangGraph

**Target length:** 30 minutes · **Use case:** VPN support (an example of agent architecture)

## Run of show

| Time | Segment |
|---|---|
| 0:00–3:00 | Define an AI agent and frame the project |
| 3:00–7:00 | Map architecture and end-to-end execution |
| 7:00–16:00 | Inspect Gemini, tools, state, nodes, edges, and routing |
| 16:00–24:00 | Live demo: retrieve, act, observe, continue |
| 24:00–28:00 | Limitations and design takeaways |
| 28:00–30:00 | Questions and conclusion |

## 1. Opening: what is an agent? (0:00–3:00)

**Say:** “An AI agent uses a language model to interpret a request, choose whether to act, call tools when useful, observe their results, and continue until it can respond. In this project, Gemini supplies the reasoning and tool choice; LangGraph makes the state and control flow explicit. The VPN support scenario gives us concrete tools and data to see that loop in action.”

Set expectations: this is a **single-agent** workflow, not a collection of agents. Ask the audience to watch for four things as we go: what the model sees, how it requests an action, who executes that action, and how the result gets back to the model.

**Show:** [`tech_support_agent.py`](../tech_support_agent.py), lines 14–23 and 189–191.

## 2. Architecture and execution flow (3:00–7:00)

```mermaid
flowchart LR
    U[User / CLI] --> S[MessagesState]
    S --> C[chatbot node]
    C <--> G[Gemini with bound tool schemas]
    C --> R{tools_condition}
    R -->|tool call| T[ToolNode]
    R -->|no tool call| E[END / final answer]
    T --> K[Knowledge search: FAISS]
    T --> D[Ticket and access tools: SQLite]
    K --> T
    D --> T
    T -->|tool result in messages| C
```

**Say:** “The CLI sends the conversation as graph state. The chatbot node calls Gemini. If Gemini returns tool calls, the conditional edge sends them to the tools node; the tool result is added to the message history and the graph returns to the chatbot. That loop can repeat. When the model responds without a tool call, routing ends the graph and the CLI prints the answer.”

Walk left to right through the diagram. Explain that FAISS serves document retrieval, while SQLite backs the ticket and VPN access tools. Stress that the arrows show control flow: tools do not decide the next step; Gemini receives the tool result and can answer or request another action.

**Show:** `MessagesState` at lines 193–194; `chatbot` at 250–253; graph nodes, edges, and compile at 260–266; CLI invocation at 268–278.

## 3. Explain the building blocks (7:00–16:00)

- **LLM:** `ChatGoogleGenerativeAI` configures `gemini-3.6-flash` at lines 17–23. The code uses the native Google integration. Embeddings for retrieval use `gemini-embedding-2` and the existing FAISS index at lines 25–40.
- **Tools:** the list and `llm.bind_tools(tools)` are at lines 189–191. It contains knowledge search plus four SQLite ticket/access functions. `kb_tool` is created at lines 42–49. For examples of side-effecting tools, show `create_support_ticket` (58–81) or `update_ticket` (123–152).
- **State:** `MessagesState` carries the `messages` list. `chatbot` reads it, prepends `SYSTEM_PROMPT`, and returns the model response as a message (250–253). The CLI keeps conversation history in memory (270–277); there is no checkpointer in this graph.
- **Nodes and edges:** nodes are named `chatbot` and `tools` (261–262). The graph starts at `chatbot` (263), routes conditionally after it (264), and returns from `tools` to `chatbot` (265).
- **Conditional routing and loop:** `tools_condition` checks whether the latest model message has tool calls. It routes to `ToolNode` to execute them or to `END` otherwise (258, 264). `ToolNode` runs the selected tool; then the edge back to `chatbot` lets Gemini interpret the result and decide whether another action is needed.

**Say:** “A node is a step; an edge is a transition. The model chooses an action by emitting a structured tool call, and the graph routes and executes it. LangGraph is managing orchestration and message state; it is not a second reasoning model. This is one agent with a tool executor, not a multi-agent system.”

Spend a moment tracing one hypothetical turn: a user asks a setup question; Gemini requests the knowledge search tool; `ToolNode` runs it and returns retrieved text; Gemini reads that result and writes the user-facing answer. Then contrast a workflow action: a ticket tool writes to SQLite. The LLM proposes and interprets actions, while the Python tool implementation performs the database operation.

Point to the workflow guidance in `SYSTEM_PROMPT` (199–247). It tells the model the intended order of actions, such as searching first and collecting required details before ticket creation. Clarify that these rules are prompt guidance; the application does not add a separate approval gate around tool execution.

## 4. Live demo: retrieve, act, observe, continue (16:00–24:00)

Start from the project directory with the configured environment and existing index/database:

```bash
.venv/bin/python tech_support_agent.py
```

**Demo A — retrieval (about 3 min):** Ask: **“How do I troubleshoot a VPN connection?”** Point out the knowledge-base search tool call, then the answer. Ask the audience what happened between the question and answer: Gemini chose a tool, the graph routed it, the retriever returned relevant guide content, and Gemini composed the response.

**Demo B — conversational state (about 2 min):** Ask a follow-up such as **“Can you summarize the first step?”** Explain that the CLI passes the accumulated `conversation` back to `agent.invoke`, so the model can use prior turns while this process is running.

**Optional action walkthrough (about 3 min):** Avoid creating or changing shared demo records live. Instead show `create_support_ticket` (58–81) or `update_ticket` (123–152) and explain the tool's input, database write, and returned confirmation. If using a disposable database in a rehearsed setup, demonstrate the write there and inspect the resulting row. The tool call is the same architecture as retrieval; only the tool's side effect differs.

**Show the trace in code:** search tool definition, lines 42–49; `ToolNode` and conditional edge, 258–265; conversation passed to `invoke`, 270–278. The actual model may vary in wording or tool behavior; if the live call is unavailable, walk through those lines and the diagram.

## 5. Limitations and design takeaways (24:00–28:00)

**Say:** “This is a useful teaching demo, not a production service. Conversation history is in memory and the compiled graph has no checkpointer, so a restart loses the conversation. The graph has no authentication, durable session management, or human approval step. Workflow rules mostly live in the prompt. Those are clear places to extend the architecture.”

Tie each limitation to the design: add a LangGraph checkpointer for resumable state; add application-level authorization and approval for sensitive tools; add tests and observability around nodes and tool outcomes. Keep this section focused on what the architecture teaches rather than on the VPN issue itself.

## 6. Questions and conclusion (28:00–30:00)

**Say:** “The core pattern is model, state, tools, and graph control flow. LangGraph makes the agent loop readable: reason, route, act, observe, and continue or finish. This project demonstrates that pattern with Gemini, retrieval, and local tools; VPN support is simply the example domain.”

**Reference map:** model 17–23 · retrieval setup 25–49 · tools 58–186 · state and prompt 193–247 · chatbot 250–253 · graph 260–266 · CLI 268–278.
