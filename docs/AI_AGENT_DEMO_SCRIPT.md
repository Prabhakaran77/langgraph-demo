# AI Agents with LangGraph

**10–15 minute beginner presentation** · VPN support is the project example

## Slide 1 — What makes it an agent? (1 min)

**Visual:** `Question → Think → Act if needed → Answer`

**Key points:**

- A **model** writes and understands language.
- An **agent** uses a model and can also choose actions.
- A **tool** is an action the program knows how to perform.

**Code:** [`tech_support_agent.py`](../tech_support_agent.py), `llm` setup (14–23), tool binding (189–191).

**Say:** “A model can answer a question. An agent can also decide it needs help from a tool, use that tool, and then answer. In our project Gemini is the model, Python functions are tools, and LangGraph will organize the steps. VPN support is just our example.”

**Transition:** “Here is the whole system in one picture.”

## Slide 2 — The big picture (2 min)

**Visual:** Follow the arrows. LangGraph is inside the box; Gemini and the local data stores are outside it.

```mermaid
flowchart LR
    U[User] --> CLI[Chat in terminal]
    CLI --> S
    subgraph LG[LangGraph workflow]
        S[Message state] --> C[Chatbot step]
        C --> R{Tool needed?}
        R -->|Yes| T[Run tool]
        T -->|Result| C
        R -->|No| E[Finish]
    end
    C <-->|Ask / reply| G[Gemini model]
    T -->|Find useful text| F[(FAISS search index)]
    T -->|Read / save records| D[(SQLite database)]
    E --> CLI
    PDF[VPN guide] -. prepared before chat .-> B[Build search index]
    B --> F
```

**Key points:**

- The model decides whether a tool could help; LangGraph routes the work.
- Tools search FAISS or access SQLite, then send results back into the conversation.
- The final response returns through the terminal to the user.

**Code:** Main flow: `tech_support_agent.py`, `chatbot` (250–253), graph (260–266), terminal loop (268–278). The guide and database setup are separate scripts.

**Say:** “The user types into the terminal. LangGraph sends the conversation to the chatbot step, which asks Gemini what to do. If a tool is needed, LangGraph runs it and returns its result to the chatbot. If not, the graph finishes and the terminal shows the answer.”

**Transition:** “Let’s look first at the part that understands the question.”

## Slide 3 — The model: Gemini (1–2 min)

**Visual:** `App → Gemini → App`; show a key icon beside the connection, with no key value displayed.

**Key points:**

- Gemini is the language model; it is one part of the agent.
- The app reads `GEMINI_API_KEY` from environment configuration to connect.
- The app sends the conversation and available tool descriptions to Gemini.

**Code:** `tech_support_agent.py`, configuration and key (1–12); `ChatGoogleGenerativeAI` setup (14–23); tools are attached to the model at (189–191). The key is passed directly to the model client.

**Say:** “Think of Gemini as a knowledgeable partner we can ask for help. We send it the conversation and explain which actions are available. It may answer in words or request an action. The API key is like a pass that lets the program connect to Gemini; it is not the agent itself.”

**Transition:** “Those actions are tools. One of them lets the model look up information in documents.”

## Slide 4 — Finding information: embeddings and FAISS (2 min)

**Visual:** `Guide → small text pieces → searchable index → matching pieces for a question`.

**Key points:**

- An **embedding** is a numerical description of text that helps find related passages.
- **FAISS** is the local search index; it stores and finds those passages.
- **RAG** means finding relevant text first, then giving it to the model to help answer.

**Code:** [`build_knowledge_base.py`](../build_knowledge_base.py), load and split guide (10–20), embed and save FAISS index (22–37). At chat time, `tech_support_agent.py` loads the index and picks four matches (30–40), then creates `search_vpn_knowledge_base` (42–49).

**Say:** “Imagine a big manual with a useful paragraph hidden inside. We prepare the manual for search by splitting it into small pieces and turning each piece into numbers. FAISS helps find the pieces related to a question. The agent can give those pieces to Gemini so the answer is based on the guide.”

**Transition:** “The agent can also use tools that look up or save application records.”

## Slide 5 — Taking action: tools and SQLite (2 min)

**Visual:** `Gemini requests an action → LangGraph runs Python function → SQLite record`.

**Key points:**

- A **tool** is a named function with a job and required inputs.
- Python performs the actual work; the model requests the tool.
- SQLite holds app records such as tickets and VPN access status.

**Code:** Tool list and binding: `tech_support_agent.py` (189–191). For example, `create_support_ticket` (58–81) inserts a ticket; `check_vpn_user` (84–120) reads status and may reactivate access. Table definitions: [`init_db.py`](../init_db.py), (13–28).

**Say:** “A tool is like asking a colleague to do a specific job. Gemini can request ‘create a ticket’ and provide the needed details. The Python function writes that record to SQLite and returns a result. The model does not directly edit the database.”

**Transition:** “LangGraph connects these pieces and keeps track of what has happened.”

## Slide 6 — LangGraph: state and the agent loop (2 min)

**Visual:** `Chatbot → Choose route → Tool → Chatbot → Answer` with a second arrow from “Choose route” to “Finish”.

**Key points:**

- **State** is the information carried between steps; here it is the message conversation.
- **Nodes** are steps (`chatbot`, `tools`); **edges** say where to go next.
- A **conditional route** chooses the tool step or the finish step; the return edge makes a loop.

**Code:** `MessagesState` (193–194); `chatbot` function (250–253); `StateGraph`, nodes, edges, routing and compile (257–266). `tools_condition` and `ToolNode` are imported at (257–258). The terminal passes conversation history to `agent.invoke` (270–278).

**Say:** “LangGraph is like a simple map for the program. The message state is what the program carries along. The chatbot and tool runner are steps on the map. After Gemini replies, the conditional route checks whether it asked for a tool. If yes, the tool runs and the result returns to the chatbot. If not, the graph finishes.”

**Transition:** “Let’s follow one question through that map from beginning to end.”

## Slide 7 — One question, start to finish (2 min)

**Visual:** Highlight the same arrows from Slide 2, one at a time.

**Key points:**

- User asks: “How do I troubleshoot a VPN connection?”
- Gemini can request document search; the tool returns matching text through the graph.
- Gemini uses the tool result to write the answer; the terminal displays it.

**Code:** Prompt guidance to search first: `tech_support_agent.py` (199–205). Model call and message result: `chatbot` (250–253). Conditional route and return loop: graph (260–266). Terminal input/output: (270–278).

**Say:** “The question enters the message state. Gemini sees the instruction to search the guide and can request the search tool. LangGraph sends that request to the tool runner. The matching text comes back into the conversation, Gemini uses it to answer, and the terminal shows the response. The same loop can run again if another tool is needed.”

**Transition to live demo:** “We’ve seen the path in the code. Now I’ll run the agent and we can watch that same handoff happen live.”

## Slide 8 — Live demo (presenter-led, 1–3 min)

**Visual:** Terminal beside the architecture picture.

**Key points:**

- Run `.venv/bin/python tech_support_agent.py` from the project folder.
- Ask a guide question and observe whether Gemini requests knowledge search.
- Point out the tool result returning to Gemini before the final answer.

**Code:** Entry point and invocation: `tech_support_agent.py` (268–278). Search tool and routing: (42–49, 258–265).

**Say:** “As I ask this, watch for three things: the model’s choice, the tool’s result, and the final response. The exact wording or tool choice can vary, but the graph structure stays the same.”

**Transition:** “That is the whole pattern in action.”

## Slide 9 — The idea to remember (1 min)

**Visual:** `Model + tools + state + LangGraph flow = AI agent`.

**Key points:**

- The model understands and chooses.
- Tools do useful work and return results.
- LangGraph connects the steps until the agent can answer.

**Say:** “An AI agent combines a model with useful actions and a way to manage the steps. Here Gemini makes decisions, tools search information or work with records, and LangGraph carries the conversation and routes each step. That pattern is the main lesson; VPN support is just the example.”

## Presenter notes

- Keep the diagram simple; explain one box at a time.
- FAISS is a local index loaded from `faiss_index` (`tech_support_agent.py:37–40`), not a hosted database.
- Do not display `.env` or API key values. `GEMINI_API_KEY` is loaded at `tech_support_agent.py:1–12`.
- Conversation history is held in the terminal process; the graph has no checkpointer (`tech_support_agent.py:266, 270–277`).
