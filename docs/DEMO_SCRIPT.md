# Demo Script: Building an AI Agent with LangGraph

**Target length:** 5–7 minutes · **Use case:** VPN support (an example of agent architecture)

## 1. Opening: what is an agent? (30 sec)

**Say:** “An AI agent uses a language model to interpret a request, choose whether to act, call tools when useful, observe their results, and continue until it can respond. In this project, Gemini supplies the reasoning and tool choice; LangGraph makes the state and control flow explicit. The VPN support scenario gives us concrete tools and data to see that loop in action.”

**Show:** [`tech_support_agent.py`](../tech_support_agent.py), lines 14–23 and 189–191.

## 2. Architecture and execution flow (1 min)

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

**Show:** `MessagesState` at lines 193–194; `chatbot` at 250–253; graph nodes, edges, and compile at 260–266; CLI invocation at 268–278.

## 3. Explain the building blocks (2 min)

- **LLM:** `ChatGoogleGenerativeAI` configures `gemini-3.6-flash` at lines 17–23. The code uses the native Google integration. Embeddings for retrieval use `gemini-embedding-2` and the existing FAISS index at lines 25–40.
- **Tools:** the list and `llm.bind_tools(tools)` are at lines 189–191. It contains knowledge search plus four SQLite ticket/access functions. `kb_tool` is created at lines 42–49. For examples of side-effecting tools, show `create_support_ticket` (58–81) or `update_ticket` (123–152).
- **State:** `MessagesState` carries the `messages` list. `chatbot` reads it, prepends `SYSTEM_PROMPT`, and returns the model response as a message (250–253). The CLI keeps conversation history in memory (270–277); there is no checkpointer in this graph.
- **Nodes and edges:** nodes are named `chatbot` and `tools` (261–262). The graph starts at `chatbot` (263), routes conditionally after it (264), and returns from `tools` to `chatbot` (265).
- **Conditional routing and loop:** `tools_condition` checks whether the latest model message has tool calls. It routes to `ToolNode` to execute them or to `END` otherwise (258, 264). `ToolNode` runs the selected tool; then the edge back to `chatbot` lets Gemini interpret the result and decide whether another action is needed.

**Say:** “A node is a step; an edge is a transition. The model chooses an action by emitting a structured tool call, and the graph routes and executes it. LangGraph is managing orchestration and message state; it is not a second reasoning model. This is one agent with a tool executor, not a multi-agent system.”

## 4. Quick live demo (1–2 min)

Start from the project directory with the configured environment and existing index/database:

```bash
.venv/bin/python tech_support_agent.py
```

Ask: **“How do I troubleshoot a VPN connection?”** Point out the knowledge-base search tool call, then the answer. If time permits, ask a follow-up that clarifies the model sees conversation history. This keeps the demo focused on retrieval and the agent loop without creating or changing database records.

**Show the trace in code:** search tool definition, lines 42–49; `ToolNode` and conditional edge, 258–265. The actual model may vary in wording or tool behavior; if the live call is unavailable, walk through those lines and the diagram.

## 5. Conclusion (20 sec)

**Say:** “The core pattern is model, state, tools, and graph control flow. LangGraph makes the agent loop readable: reason, route, act, observe, and continue or finish. This project demonstrates that pattern with Gemini, retrieval, and local tools; VPN support is simply the example domain.”

**Reference map:** model 17–23 · retrieval setup 25–49 · tools 58–186 · state and prompt 193–247 · chatbot 250–253 · graph 260–266 · CLI 268–278.
