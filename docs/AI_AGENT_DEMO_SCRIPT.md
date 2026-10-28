# Building an AI Agent with LangGraph

**Presentation length:** 10–15 minutes · **Project example:** VPN support

## Slide 1 — From question to useful action (1 min)

**Suggested visual/layout:** Title plus a simple question → decision → action → answer motif.

**Key points:** An LLM generates and interprets language. An AI agent is a system that uses an LLM to choose and perform actions, observe results, and continue. LangGraph coordinates that process. They are related, but not interchangeable.

**Code:** [`tech_support_agent.py`](../tech_support_agent.py), LLM setup 14–23; tool binding 189–191; graph 260–266.

**Say:** “A language model can answer a question. An agent can also decide that it needs information or an action, request a tool, use the result, and then answer. In this project Gemini provides the language reasoning, Python tools perform concrete work, and LangGraph coordinates the steps. VPN support is the example domain; the reusable idea is the agent architecture.”

**Transition:** “Let’s first see the whole system, then we’ll follow one request through it.”

## Slide 2 — Architecture at a glance (2 min)

**Suggested visual/layout:** Use this left-to-right diagram. The LangGraph boundary contains the state and graph control flow; Gemini is a provider service, and FAISS/SQLite are local data stores used by tools.

```mermaid
flowchart LR
    U[User] --> CLI[CLI input / output]
    CLI -->|messages| S
    subgraph LG[LangGraph workflow — project orchestration]
        S[MessagesState]
        C[chatbot node]
        R{conditional routing}
        T[ToolNode executes requested tools]
        S --> C --> R
        R -->|tool calls| T
        R -->|no tool call| E[END]
        T -->|tool results added to messages| C
    end
    C <-->|prompt, history, tool schemas / response| G[Gemini service<br/>chat: gemini-3.6-flash]
    KEY[GEMINI_API_KEY<br/>loaded from .env] -. authenticates .-> G
    G -. embedding requests .-> B
    T -->|retrieve relevant chunks| V[(Local FAISS index)]
    T -->|read / write application records| DB[(Local SQLite<br/>support_demo.db)]
    E -->|final message| CLI
    CLI --> U
    PDF[vpn_user_guide.pdf] -. indexed ahead of runtime .-> B[build_knowledge_base.py<br/>Gemini embeddings + chunking]
    B --> V
    BOOT[init_db.py] -. creates tables / seeds users .-> DB
```

**Key points:** Arrows show actual runtime control and data flow. The PDF indexing and SQLite bootstrap scripts prepare local data; they are not nodes in the live graph. Gemini is called by the chatbot node, and tools are executed by LangGraph's `ToolNode`.

**Code:** Runtime graph and CLI: 250–278. External/data setup: `build_knowledge_base.py` 10–37; `init_db.py` 13–47.

**Say:** “The user speaks to a command-line loop. The loop passes messages into LangGraph. Its chatbot step calls Gemini, and its router either ends with an answer or hands tool calls to the tool executor. Those tools can search the local vector index or access application data in SQLite. Tool results return to the model through the graph state.”

**Transition:** “Now that we can see the boundaries, let’s unpack each block and connect it to the implementation.”

## Slide 3 — Gemini, credentials, and the model (2 min)

**Suggested visual/layout:** Three connected boxes: `.env` key → Gemini API → LangChain model object in the application.

**Key points:** The LLM is the model interface, not the entire agent. A key authenticates API requests; it is configuration, not agent logic. The chat model is `gemini-3.6-flash` via `ChatGoogleGenerativeAI`. The same Gemini API key is passed to the embedding client, configured through an OpenAI-compatible endpoint. Never show the key value on screen.

**Code:** `tech_support_agent.py` 1–23: `load_dotenv`, `GEMINI_API_KEY`, `ChatGoogleGenerativeAI`, model configuration. Embeddings endpoint and key: 25–36.

**Steps to narrate:** (1) Load environment variables. (2) Read `GEMINI_API_KEY`. (3) Construct the Gemini chat model. (4) Later, bind tool schemas so the model can request available actions. The native Google chat integration is intentional: the source notes Gemini 3 tool-call thought signatures at lines 14–17.

**Say:** “Think of Gemini as the reasoning engine the application consults. We configure a model and credentials, then send it messages and available tool descriptions. The model can return ordinary text or structured tool calls. The key lets the application authenticate; it does not itself create an agent.”

**Transition:** “To make answers grounded in project documents, we prepare a searchable vector index and expose retrieval as one of the tools.”

## Slide 4 — Embeddings, FAISS, and RAG (2 min)

**Suggested visual/layout:** PDF → text chunks → embeddings → FAISS; at runtime, question → retriever → relevant chunks → Gemini answer.

**Key points:** An embedding represents text as a vector so similar content can be retrieved. FAISS is the local vector index. RAG means retrieving relevant text and making it available to the LLM for answering; it is not model fine-tuning. Here, retrieval is wrapped as a named tool, so Gemini can choose it.

**Code:** Index build: [`build_knowledge_base.py`](../build_knowledge_base.py), PDF load 10–14, chunking 16–20, embeddings/vectorstore save 22–37. Runtime load and top-4 retriever: `tech_support_agent.py` 25–49; `kb_tool` definition 42–49.

**Steps to narrate:** The build script loads the VPN guide, splits it into 1,000-character chunks with 200-character overlap, embeds the chunks with `gemini-embedding-2`, builds FAISS, and saves it. At startup the application loads the saved index, configures retrieval of four chunks, and exposes `search_vpn_knowledge_base` as a tool.

**Say:** “If I ask a document question, Gemini can request a search. The retriever finds relevant chunks in FAISS, and that text comes back as a tool result. Gemini then uses the retrieved context to formulate its answer. The index is stored locally; embedding requests use Gemini.”

**Transition:** “Retrieval is one tool. The same interface can also connect the agent to application data.”

## Slide 5 — Tools and SQLite application data (2 min)

**Suggested visual/layout:** Gemini tool request → `ToolNode` → two branches: knowledge search / SQLite functions.

**Key points:** A tool is a callable capability with a name, description, and inputs. The model selects and requests it; Python implements its behavior. `ToolNode` executes calls. Five tools are bound: one retrieval tool and four SQLite functions. SQLite stores ticket and VPN access records; it is distinct from LangGraph conversation state.

**Code:** Tool definitions: `tech_support_agent.py` 42–49 and 58–186. Tool list/binding: 189–191. SQLite path: 5–7. Tables and seed data: [`init_db.py`](../init_db.py), 13–35; initializer function 38–47.

**Steps to narrate:** Show `@tool` and the inputs/docstring for `create_support_ticket` (58–81), then its SQLite insert and return value. Or show `update_ticket` (123–152). Point out that `check_vpn_user` (84–120) can update a record by reactivating an inactive user; this illustrates why tool code has real side effects. The model asks for the tool, but the function performs the database operation.

**Say:** “A tool gives an agent a way to affect or inspect the world. Here, tools read or write SQLite. The conversational history lives in graph messages; tickets and access statuses live in database tables. Those are separate kinds of state.”

**Transition:** “We’ve seen the model and capabilities. LangGraph makes the agent’s state and repeated control flow explicit.”

## Slide 6 — State, nodes, edges, routing, and the loop (2 min)

**Suggested visual/layout:** Highlight the `LangGraph workflow` subgraph from Slide 2; animate chatbot → router → tools → chatbot, with END as the alternate route.

**Key points:** `MessagesState` carries the messages. `chatbot` prepends the system prompt, invokes Gemini, and returns its response. `ToolNode` executes calls. Edges connect steps; `tools_condition` conditionally chooses tool execution or end. This is one agent reasoning node plus a tool executor, not multiple agents.

**Code:** State import: `tech_support_agent.py` 193–194; system prompt: 199–247; `chatbot`: 250–253; `StateGraph`, nodes, edges, compile: 257–266; CLI invoke/history: 268–278.

**Steps to narrate:** Start at `START → chatbot`. If the last model message contains tool calls, `tools_condition` routes to `ToolNode`; the tools return messages and the edge sends execution back to `chatbot`. Gemini sees the tool results and may request another tool or return a final response, which routes to `END`. The CLI prints the final message. Conversation history is kept in a Python list for the running process; this graph has no checkpointer.

**Say:** “LangGraph is the workflow engine: state is what we carry, nodes are work steps, and edges describe what happens next. Conditional routing turns the model’s tool-call decision into a visible branch. The return edge creates the agent loop: reason, act, observe, then reason again.”

**Transition:** “Let’s run that pattern now. As I ask questions, watch which step chooses the action and where its result goes.”

## Slide 7 — Live demo transition (1–3 min)

**Suggested visual/layout:** Terminal beside the architecture diagram; highlight the active route as it happens.

**Code / launch:** From the project directory, run `.venv/bin/python tech_support_agent.py`. Entry point and invocation are `tech_support_agent.py` 268–278.

**Demo prompt:** Ask, “How do I troubleshoot a VPN connection?” Observe whether Gemini requests the knowledge-base tool. Call out the tool request, the conditional route, the retrieval result, the return to `chatbot`, and the final answer. Optionally ask a follow-up and point out that the CLI supplies prior messages on the next `agent.invoke` call.

**Say:** “Watch for the handoff: the model asks for a capability, LangGraph routes and executes it, and the result becomes context for the next model step. The final answer is still generated by Gemini. The exact wording and tool choice can vary with the live model response.”

**Transition:** “That live trace is the complete pattern we set out to understand.”

## Slide 8 — Summary (1 min)

**Suggested visual/layout:** Four labeled blocks: LLM + state + tools + graph control flow → agent.

**Key points:** Gemini reasons and chooses; tools provide capabilities; LangGraph tracks message state and orchestrates nodes and routing; FAISS and SQLite provide local data. Together these make the project’s AI agent. VPN support is the example use case.

**Say:** “An AI agent is more than an LLM call. In this implementation, Gemini interprets the request and can request actions, Python tools connect it to retrieval and application data, and LangGraph carries state and controls the loop. The model, tools, state, and graph work together to produce an answer or complete an action.”

## Presenter accuracy notes

- Do not describe FAISS as a hosted vector database: this project loads a local index from `faiss_index` (`tech_support_agent.py:37–40`).
- Do not describe PDF indexing as a runtime graph node: it is built by a separate script (`build_knowledge_base.py:10–37`).
- Do not claim durable chat memory: the CLI history is in process memory and the graph is compiled without a checkpointer (`tech_support_agent.py:266, 270–277`).
- Do not show `.env` values. The guide reports `.env` is tracked in Git; present only the variable name `GEMINI_API_KEY` if discussing configuration.
- Main references: `tech_support_agent.py` 1–278; `build_knowledge_base.py` 1–37; `init_db.py` 1–51; architecture and execution details in [`PROJECT_GUIDE.md`](PROJECT_GUIDE.md), Sections 4–6 and 10–12.
