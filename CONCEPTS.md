# NEXUS Concept Book

- **Version:** 0.2 (M4 RAG findings added)
- **Date:** 2026-12-12
- **Status:** conceptual baseline + M4 findings; live retrieval experiments remain pending
- **Rule:** every concept must be understood before it is implemented.

This book is organized as **concept cards**. Each card answers the same 12 questions so the learning is consistent and interview-ready. A card is not “complete” until it links to an implementation, an experiment, and a debugging note.

## The 12 questions

1. What is it?
2. Why was it introduced?
3. What problem does it solve?
4. How does it work internally?
5. What are its architectural components and data flow?
6. What are its real-world use cases?
7. What alternative approaches exist?
8. What are its advantages, disadvantages, and trade-offs?
9. How do we implement it in NEXUS?
10. How do we test and evaluate it?
11. What failures or limitations should we expect?
12. What did we learn from the experiment?

> Cards marked **“Finding pending”** are intentionally honest: the experiment has not run yet. Do not replace that with a guessed result.

---

# Part A — Foundations

## A1. Large language models, tokens, and context windows

1. **What:** An LLM predicts the next token from a context window of prior tokens. Tokens are subword units; the context window is the maximum input-plus-output budget the model can attend to in one call.
2. **Why:** Scaling transformers on large corpora produced general-purpose language capability without task-specific feature engineering.
3. **Problem:** It enables flexible natural-language understanding and generation, but with probabilistic behavior rather than deterministic guarantees.
4. **Internally:** Tokenization → embeddings → transformer layers with self-attention → next-token distribution → sampling/decoding. The KV cache stores attention keys/values for previously processed tokens during generation.
5. **Components/data flow:** Prompt → tokenizer → model → logits → decoder → text. In NEXUS, the prompt includes instructions, conversation, retrieved context, and tool schemas.
6. **Use cases:** Support answers, summarization, classification, extraction, planning, judging, query rewriting.
7. **Alternatives:** Classical NLP/rules, smaller fine-tuned models, retrieval-only systems, symbolic planners.
8. **Trade-offs:** General capability vs cost/latency/nondeterminism; larger context vs attention cost and “lost in the middle”; bigger models vs budget.
9. **In NEXUS:** Gemini is the initial chat model. Provider abstraction will let us swap models without rewriting the graph.
10. **Test/evaluate:** Token counts, latency, cost, output quality, context-ablation tests, structured-output validity.
11. **Failures:** Context overflow, truncation, hallucination, prompt sensitivity, token-cost spikes, rate limits.
12. **Finding (E-01, small sample):** On five short VPN texts, Gemini counted 10–22 tokens versus 10–17 for a word+punctuation baseline. The estimate tracked closely but was not exact, so it is unsuitable for billing or context-window limits. Count tokens with the real model tokenizer and reserve output budget explicitly. See `reports/m1_fundamentals_2026-12-11.json`.

## A2. Embeddings and semantic similarity

1. **What:** A learned dense vector representation of text such that semantically similar content is close in vector space.
2. **Why:** Keyword matching misses paraphrases and synonyms; embeddings enable semantic retrieval.
3. **Problem:** Maps unstructured text to a comparable numeric space for search, clustering, deduplication, and routing.
4. **Internally:** An encoder produces a fixed-size vector; similarity is usually cosine or dot product. Embedding models are trained with contrastive or related objectives.
5. **Components/data flow:** Documents → chunks → embedding model → vectors → index; query → same model → vector → nearest-neighbor search.
6. **Use cases:** RAG retrieval, semantic caching, clustering, duplicate detection, intent routing, memory search.
7. **Alternatives:** BM25/TF-IDF, learned sparse vectors (SPLADE), hybrid retrieval, cross-encoder reranking, graph traversal.
8. **Trade-offs:** Semantic recall vs exact-match precision; model dimension vs storage/latency; domain mismatch; embedding drift when the model changes.
9. **In NEXUS:** Start with Gemini embeddings; compare at least two models on the VPN corpus; store model/version metadata with every vector.
10. **Test/evaluate:** Recall@k, MRR, nDCG, clustering quality, retrieval latency, cost per million tokens.
11. **Failures:** Poor domain fit, multilingual gaps, stale index after model change, normalized-vs-unnormalized mismatch.
12. **Finding (E-01 sanity check):** Query `install VPN client Windows` ranked the Windows install question at 0.9041, the Windows download question at 0.8605, and an unrelated iPhone disconnect question at 0.6649. Ranking was correct; the absolute scores are specific to this embedding model and must not be reused as cross-model thresholds. A real gold set with recall@k is still required (E-06).

## A3. Prompting and structured output

1. **What:** Prompting is the instruction/context design for an LLM. Structured output constrains the response to a schema (JSON, Pydantic, function arguments).
2. **Why:** Free text is hard to validate and route; schemas make model output machine-usable.
3. **Problem:** Converts probabilistic text into typed decisions, plans, tool calls, and evaluations.
4. **Internally:** Instructions + examples + schema are placed in context. Providers may use JSON mode, function calling, or constrained decoding; validation happens after generation.
5. **Components/data flow:** System policy → task prompt → schema → model → parsed object → validation → repair/retry.
6. **Use cases:** Execution plans, tool arguments, judge scores, query rewrites, extraction, routing.
7. **Alternatives:** Free-text parsing, regex extraction, fine-tuning, grammar-constrained decoding, human input.
8. **Trade-offs:** Reliability vs flexibility; strict schemas can truncate nuance; retries add latency; examples consume tokens.
9. **In NEXUS:** Planner uses `ExecutionPlan`; judge uses `EvaluationResult`; future tools use typed Pydantic contracts with validation and safe failure.
10. **Test/evaluate:** Schema validity rate, repair rate, field accuracy, latency, prompt-version regression.
11. **Failures:** Invalid JSON, missing fields, hallucinated enum values, schema drift, prompt injection through retrieved text.
12. **Finding (E-01, five synthetic cases):** Zero-shot free-form JSON passed 4/5 and failed on an unescaped control character; few-shot JSON and Pydantic schema-constrained output each passed 5/5 with no errors. Prefer schema-constrained output for machine-read fields, and keep few-shot examples when free-form JSON is unavoidable. The sample is too small to claim general quality gains.

## A4. Hallucination and grounding

1. **What:** A hallucination is a fluent claim unsupported by evidence or reality. Grounding ties claims to retrieved sources or tool results.
2. **Why:** LLMs optimize plausibility, not truth; enterprise support cannot invent policies, ticket IDs, or account states.
3. **Problem:** Prevents confident wrong answers and enables auditability.
4. **Internally:** Grounding requires evidence at generation time, citation/provenance, and post-hoc claim verification. It is not guaranteed by retrieval alone.
5. **Components/data flow:** Query → retrieval/tool evidence → constrained answer → citation extraction → claim-evidence check → accept/repair/escalate.
6. **Use cases:** Policy Q&A, troubleshooting, ticket status, compliance answers, medical/legal/financial support.
7. **Alternatives:** Closed-book generation, human review, rule-based answers, abstention, deterministic templates.
8. **Trade-offs:** Grounding improves trust but adds retrieval latency and can reduce coverage; abstention is safer but less helpful.
9. **In NEXUS:** Require citations for KB claims, never claim a ticket/account state without a tool result, and escalate when evidence is missing.
10. **Test/evaluate:** Faithfulness, citation support rate, unsupported-claim rate, hallucination detection, human review.
11. **Failures:** Retrieval returns irrelevant text; model ignores evidence; citations point to the wrong chunk; stale documents; conflicting sources.
12. **Finding pending:** E-19 will build a hallucination test set and compare detectors.

## A5. Agents and agentic AI

1. **What:** An agent is an LLM-driven system that observes state, decides actions, uses tools, and iterates toward a goal. Agentic AI emphasizes autonomy, planning, and multi-step execution.
2. **Why:** Single-turn generation cannot reliably complete workflows that need tools, state, and adaptation.
3. **Problem:** Handles open-ended tasks where the next step depends on intermediate results.
4. **Internally:** A loop of model reasoning/decision → action/tool → observation → updated state → next decision, bounded by budgets and policies.
5. **Components/data flow:** State, planner, executor, tools, memory, evaluator, policy guards, stopping conditions, observability.
6. **Use cases:** Support automation, research, coding assistants, operations, workflow orchestration.
7. **Alternatives:** Deterministic workflows, rules engines, RPA, single-shot RAG, human-only handling.
8. **Trade-offs:** Autonomy vs predictability; flexibility vs cost/latency; capability vs security risk; agentic loops can fail repeatedly.
9. **In NEXUS:** The existing planner/executor/judge graph is the agent core. We add capabilities only when a measured use case needs them.
10. **Test/evaluate:** Task success, tool-selection accuracy, steps per task, escalation rate, cost, latency, policy compliance.
11. **Failures:** Loops, over-planning, tool misuse, goal drift, prompt injection, premature termination, silent failure.
12. **Finding (M1 mapping):** In `support_agent/graph.py` the graph is `START → planner → executor → (tools → executor | evaluator) → (correction → executor | finalize) → END`. It is agentic because it plans, calls tools, and iterates on tool observations; it is bounded because `max_tool_iterations=6` and `max_correction_attempts=2` cap the loops, and `recursion_limit=60` caps the graph. It is not a chatbot: a chatbot maps one message to one reply, while this graph maintains typed state, chooses tools, evaluates its own draft, and can correct or escalate before replying. See `docs/EXECUTION_FLOW.md` for the step-by-step walkthrough.

## A6. Planning and ReAct

1. **What:** Planning decomposes a goal into ordered tasks. ReAct interleaves reasoning, actions, and observations.
2. **Why:** Complex support issues need more than one step, and the correct step often depends on a tool result.
3. **Problem:** Provides structure for multi-step work while allowing adaptation.
4. **Internally:** Planner emits tasks; executor selects tools; observations update state; the loop continues until the plan is satisfied or a budget is hit.
5. **Components/data flow:** Goal → plan → action → observation → revised plan/action → answer.
6. **Use cases:** Troubleshooting, ticket workflows, research, multi-source retrieval, diagnostics.
7. **Alternatives:** Static workflow graphs, ReWOO (plan once, execute), Tree of Thoughts, reflexion, pure ReAct without an explicit plan.
8. **Trade-offs:** Explicit plans improve auditability but can be rigid; ReAct is flexible but can loop or over-call tools.
9. **In NEXUS:** The graph already separates planner and executor. We will test plan adherence and add machine-checkable step validation where valuable.
10. **Test/evaluate:** Plan validity, task completion, tool sequence correctness, replan rate, steps/tokens per success.
11. **Failures:** Plans that ignore policy, missing steps, redundant retrieval, executor drift from plan, unbounded loops.
12. **Finding pending:** Compare planner+executor vs pure ReAct in M2/M3.

## A7. Reflection and self-correction

1. **What:** The system critiques its own output or trajectory and revises it.
2. **Why:** First drafts are often incomplete or ungrounded; a second signal can catch errors before the user sees them.
3. **Problem:** Improves reliability without a human reviewer on every turn.
4. **Internally:** Generate draft → evaluate against criteria/evidence → identify issues → correct/replan → re-evaluate, with a bounded attempt count.
5. **Components/data flow:** Draft, judge, issue list, correction instructions, revised draft, pass/fail gate.
6. **Use cases:** Support answers, code review, writing, planning, tool-use validation.
7. **Alternatives:** Human review, deterministic validators, self-consistency, critic models, rule-based checks.
8. **Trade-offs:** Quality gain vs extra latency/cost; judge errors can cause false passes or endless correction; self-critique can be sycophantic.
9. **In NEXUS:** The existing evaluator/correction loop is preserved. Deterministic guards remain the primary safety mechanism; the judge is advisory plus gated.
10. **Test/evaluate:** Pass rate, false-pass/false-fail rate, correction success rate, extra cost/latency, judge-human agreement.
11. **Failures:** Judge unavailable, judge hallucination, correction loop, reward hacking, empty draft accepted (must remain blocked).
12. **Finding pending:** M9 calibrates the judge; M3 hardens deterministic blockers.

## A8. Memory

1. **What:** Memory is persisted information used across turns or sessions: conversation history, user preferences, task state, and long-term knowledge.
2. **Why:** Users expect continuity; support workflows span multiple turns and sometimes restarts.
3. **Problem:** Avoids repeating questions and enables stateful workflows such as consent, tickets, and approvals.
4. **Internally:** Short-term memory is the message/state window; long-term memory is stored and retrieved by relevance; checkpoints persist graph state.
5. **Components/data flow:** Turn → state update → checkpointer/store → next turn retrieval → prompt assembly.
6. **Use cases:** Follow-up troubleshooting, consent tracking, ticket context, personalization, durable approvals.
7. **Alternatives:** Stateless requests, client-side history, database-backed transcripts, vector memory, summary memory.
8. **Trade-offs:** Continuity vs privacy/staleness; more context vs token cost; durable state vs complexity and migration risk.
9. **In NEXUS:** Replace process-local `carry_state()` with a durable LangGraph checkpointer in M7; keep consent/idempotency durable; add long-term memory only with a clear use case.
10. **Test/evaluate:** Multi-turn task success, restart recovery, stale-memory rate, retrieval precision, privacy/retention compliance.
11. **Failures:** Lost state on restart, cross-user leakage, stale preferences, context bloat, checkpoint corruption.
12. **Finding pending:** M7 restart and multi-session tests.

## A9. Human-in-the-loop (HITL)

1. **What:** A workflow pauses for a human decision before continuing, such as approving a sensitive tool action.
2. **Why:** Some actions have real consequences and should not be fully autonomous.
3. **Problem:** Balances automation with accountability and consent.
4. **Internally:** The graph interrupts, serializes state, surfaces a request, waits for approval/denial/input, then resumes from the checkpoint.
5. **Components/data flow:** Agent proposal → policy check → interrupt → UI approval card → resume/deny → audited action.
6. **Use cases:** Ticket creation, account provisioning, refunds, data deletion, high-risk changes.
7. **Alternatives:** Pre-authorization, deterministic confirmation prompts, human-only execution, post-hoc review.
8. **Trade-offs:** Safety vs friction; durable interrupts add infrastructure; approvals can become rubber-stamped.
9. **In NEXUS:** Approval interrupts for ticket creation, VPN reactivation, provisioning, and ticket updates; approval cards in React; audit trail.
10. **Test/evaluate:** Approval compliance, resume success after restart, denial handling, time-to-approve, unauthorized-action rate.
11. **Failures:** Approval lost on restart, UI cannot resume, approval bypass via another tool, stale approval applied to a different action.
12. **Finding pending:** M7 approval/restart tests.

## A10. Deterministic vs autonomous behavior, routing, and stopping conditions

1. **What:** Deterministic paths follow fixed rules; autonomous paths let the model choose. Routing selects the next path. Stopping conditions bound execution.
2. **Why:** Not every step should be model-decided; reliability requires guardrails and budgets.
3. **Problem:** Prevents runaway agents, policy violations, and unpredictable cost.
4. **Internally:** Classifiers/rules choose paths; graph edges enforce transitions; counters, timeouts, and success checks terminate loops.
5. **Components/data flow:** Input classification → route → node execution → condition check → continue/stop/escalate.
6. **Use cases:** Consent gates, tool prerequisites, escalation, retrieval routing, multi-agent handoff.
7. **Alternatives:** Fully autonomous ReAct, fully deterministic workflow, hybrid routing.
8. **Trade-offs:** Determinism improves safety/testability but reduces flexibility; autonomy improves coverage but increases risk.
9. **In NEXUS:** Keep deterministic guards for consent, ticket prerequisites, side effects, and sensitive actions; use model routing only where ambiguity is real.
10. **Test/evaluate:** Route accuracy, policy violation rate, loop termination, escalation correctness, latency.
11. **Failures:** Misrouting, dead ends, oscillation, premature stop, infinite loop, policy bypass.
12. **Finding (M1 mapping):** Executor routing is model-decided inside a bounded loop; consent, ticket prerequisites, side effects, and verification are deterministic guards. The correction loop stops at `max_correction_attempts=2`, tool loops at `max_tool_iterations=6`, and the graph at `recursion_limit=60`. The decision table below is the M1 review artefact.

| Decision | Deterministic or autonomous | Why |
| --- | --- | --- |
| Plan the steps | Autonomous (planner LLM, typed schema) | Ambiguous requests need decomposition |
| Choose a tool | Autonomous (executor LLM, allow-listed tools) | Intent varies by turn |
| Repeat tool calls | Deterministic cap (`max_tool_iterations`) | Prevent loops and cost spikes |
| Create a ticket | Deterministic prerequisites + tool execution | Side effect must be justified and idempotent |
| Provision/reactivate VPN | Deterministic consent + approval gate | Sensitive account change |
| Evaluate a draft | Autonomous judge + deterministic blockers | Judge can be wrong or unavailable |
| Correct a draft | Deterministic attempt cap | Bound latency and cost |
| Escalate | Deterministic after failed checks | Never let an unverified answer pass as verified |
| Route next node | Deterministic graph edges and route functions | Testable, observable transitions |
| Stop the graph | Deterministic recursion/attempt limits | Reliability and budget protection |

## A11. Multi-agent systems

1. **What:** Multiple agents with specialized roles collaborate through delegation, handoff, or a supervisor.
2. **Why:** Specialization can improve complex tasks and isolate tools/prompts.
3. **Problem:** Manages complexity that a single prompt/graph struggles to hold.
4. **Internally:** A supervisor plans and delegates; specialists execute; shared state or messages carry results; a termination policy ends the workflow.
5. **Components/data flow:** Supervisor → specialist(s) → results → synthesis → verification → answer.
6. **Use cases:** Research, support triage, coding, operations, retrieval + diagnosis + ticketing.
7. **Alternatives:** Single agent with tools, deterministic pipeline, graph of nodes, human team.
8. **Trade-offs:** Modularity vs coordination overhead, latency, cost, state conflicts, and harder debugging.
9. **In NEXUS:** Experiment with retrieval, diagnostics, and ticketing specialists. Keep multi-agent opt-in unless it beats the single agent on the same eval.
10. **Test/evaluate:** Task success, handoff accuracy, redundancy, latency, tokens, failure recovery.
11. **Failures:** Agents loop, disagree, duplicate work, lose context, or escalate to each other indefinitely.
12. **Finding pending:** E-18.

## A12. Tool calling and MCP

1. **What:** Tool calling lets a model request a typed function with arguments. MCP is an open protocol for exposing tools/resources/prompts to AI applications.
2. **Why:** Models need reliable ways to act on systems and access external context.
3. **Problem:** Standardizes integration, validation, and discovery instead of ad-hoc prompt hacks.
4. **Internally:** Tool schemas are provided to the model; the model emits a call; the runtime validates and executes; the result returns as an observation. MCP adds a client/server transport and capability negotiation.
5. **Components/data flow:** Tool registry → schema → model call → validator → executor → result → state.
6. **Use cases:** Ticketing, account lookup, provisioning, KB search, calendars, databases, internal APIs.
7. **Alternatives:** Direct function calling, REST wrappers, plugins, workflow nodes, MCP.
8. **Trade-offs:** MCP improves reuse/interoperability but adds protocol, security, and operational complexity; direct binding is simpler but less portable.
9. **In NEXUS:** Keep direct tools for core support actions; expose a safe subset through MCP in M7; compare both.
10. **Test/evaluate:** Tool-selection accuracy, argument validity, authorization, idempotency, latency, error recovery.
11. **Failures:** Wrong tool, malformed arguments, unauthorized action, duplicate side effects, schema drift, prompt-injected tool use.
12. **Finding pending:** E-17.

## A13. Agent reliability and stopping conditions

1. **What:** Reliability is the probability that an agent completes the task correctly and safely under expected failures. Stopping conditions define when it must stop.
2. **Why:** Agents can loop, over-call tools, or continue after success.
3. **Problem:** Protects users, systems, and budgets from runaway behavior.
4. **Internally:** Budgets (steps, tokens, time, cost), success predicates, policy guards, retry limits, fallback/escalation paths.
5. **Components/data flow:** Counters → condition checks → route to continue/stop/escalate → final status.
6. **Use cases:** Support automation, approvals, retrieval loops, multi-agent handoff.
7. **Alternatives:** No limits (unsafe), fixed step counts, model-decided stop, external watchdog.
8. **Trade-offs:** Tight limits improve safety but may truncate legitimate work; loose limits improve coverage but increase cost/risk.
9. **In NEXUS:** Keep executor/tool/correction limits; add time/token/cost budgets and explicit terminal statuses.
10. **Test/evaluate:** Loop rate, timeout rate, premature-stop rate, escalation correctness, cost per task.
11. **Failures:** Infinite loop, repeated identical tool calls, stop before evidence, silent truncation.
12. **Finding pending:** M7/M8 failure tests.

---

# Part B — Agent Frameworks

## B1. Agent orchestration frameworks (LangGraph, CrewAI, Google ADK, OpenAI Agents SDK, LlamaIndex, Pydantic AI, Microsoft Agent Framework)

1. **What:** Frameworks that provide abstractions for models, tools, state, orchestration, memory, tracing, and deployment.
2. **Why:** They reduce boilerplate and encode patterns, but they also impose opinions and lock-in.
3. **Problem:** Help teams build agent workflows faster and more consistently.
4. **Internally:** Each framework has a graph/agent/runner abstraction, a state or message model, tool adapters, and integrations for models/tracing.
5. **Components/data flow:** Input → runner/agent/graph → model/tool loop → state/memory → output/trace. Details differ by framework.
6. **Use cases:** Support agents, research, coding, RAG, multi-agent workflows.
7. **Alternatives:** LangGraph’s explicit graph, CrewAI’s crews, ADK’s agent/tool model, OpenAI’s handoffs/guardrails, LlamaIndex’s workflows, Pydantic AI’s typed agents, Microsoft’s agent framework; or a custom loop.
8. **Trade-offs:** Abstraction speed vs control; ecosystem vs lock-in; explicit graphs vs implicit agent loops; maturity and docs vary.
9. **In NEXUS:** LangGraph remains the baseline. All seven are compared on one VPN task in M2; the decision is recorded in an ADR.
10. **Test/evaluate:** Same task fixture, setup time, LOC, state/memory, tools, HITL, streaming, tracing, deployment, latency, failure modes.
11. **Failures:** Framework-specific bugs, hidden prompts, opaque state, upgrade churn, incompatible tool schemas.
12. **Finding pending:** E-02 framework parity matrix.

**Framework-specific notes:**

- **LangChain + LangGraph:** Explicit state graph, checkpoints, interrupts, streaming, LangSmith integration. Strong fit for auditable workflows; can become verbose.
- **CrewAI:** Role/goal/task crews; fast to prototype collaboration; less explicit control over low-level graph transitions.
- **Google ADK:** Agent/tool/session model integrated with Google ecosystem; evaluate portability and local dev experience.
- **OpenAI Agents SDK:** Lightweight agents, handoffs, guardrails, tracing; strong if using OpenAI models, but provider flexibility must be tested.
- **LlamaIndex:** Excellent ingestion/indexing/query abstractions and workflows; strong RAG fit, agent orchestration is evolving.
- **Pydantic AI:** Typed, Pythonic agents with validation; strong for structured outputs and testability; smaller ecosystem.
- **Microsoft Agent Framework:** Enterprise-oriented orchestration and Azure integration; evaluate maturity and cross-cloud fit.

---

# Part C — RAG and Retrieval

## C1. Traditional RAG

1. **What:** Retrieve relevant documents, add them to the prompt, and generate an answer grounded in them.
2. **Why:** LLMs lack private/current knowledge and hallucinate when asked about it.
3. **Problem:** Grounds answers in an external corpus without retraining the model.
4. **Internally:** Ingest → chunk → embed → index → query → retrieve top-k → rerank/compress → generate → cite.
5. **Components/data flow:** Sources, parser, chunker, embedding model, vector index, retriever, prompt builder, LLM, citation layer.
6. **Use cases:** Support KB Q&A, policy search, documentation assistants, enterprise search.
7. **Alternatives:** Fine-tuning, long-context stuffing, keyword search, knowledge graphs, CAG.
8. **Trade-offs:** Freshness/control vs retrieval errors; top-k recall vs context bloat; latency/cost vs grounding.
9. **In NEXUS:** Replace the single PDF/FAISS demo with multi-source ingestion, pgvector, metadata, and citations in M4.
10. **Test/evaluate:** Recall@k, context precision/recall, faithfulness, answer relevance, citation accuracy, latency.
11. **Failures:** Missing documents, bad chunks, embedding mismatch, irrelevant context, lost-in-the-middle, stale index.
12. **Finding (M4):** the end-to-end path now exists — manifest → parse → chunk → embed/cache → pgvector → ACL-filtered top-k → citations → SSE/UI. Offline fake embeddings proved plumbing (9 documents, 96 chunks, 0 errors), but there is no retrieval-quality result yet: E-04 is blocked on key rotation.

## C2. Document ingestion and preprocessing

1. **What:** The pipeline that extracts, cleans, normalizes, structures, and versions source documents.
2. **Why:** Garbage in, garbage out; retrieval quality is bounded by ingestion quality.
3. **Problem:** Turns heterogeneous sources into consistent, searchable, attributable chunks.
4. **Internally:** Fetch → parse (PDF/HTML/Markdown/DB) → clean → detect structure → extract metadata → chunk → embed → index → record lineage.
5. **Components/data flow:** Connectors, parsers, cleaners, metadata schema, chunker, embedding worker, index writer, manifest.
6. **Use cases:** Runbooks, PDFs, wikis, tickets, policies, FAQs, release notes.
7. **Alternatives:** Manual curation, managed ingestion services, ETL pipelines, OKF packaging.
8. **Trade-offs:** Cleaning improves signal but can remove meaning; metadata improves filtering but adds cost; incremental vs full reindex.
9. **In NEXUS:** Multi-source manifest with owner, version, ACL tags, page/section, checksum, and ingestion timestamp.
10. **Test/evaluate:** Parse success, chunk integrity, metadata completeness, duplicate rate, reindex reproducibility.
11. **Failures:** Scanned PDFs without OCR, broken tables, encoding issues, duplicate documents, stale versions, lost page numbers.
12. **Finding (M4):** the manifest-driven pipeline ingested the PDF plus 8 synthetic Markdown/HTML documents into 96 recursive chunks with 0 errors and 14,523 estimated tokens. PDF pages, Markdown headings, HTML boilerplate removal, checksums, versions, ACL tags, and deterministic chunk IDs are recorded. This is a pipeline result with fake embeddings, not a quality result; see `reports/ingestion/ing_20261212T062209Z_77d2499c.json`.

## C3. Chunking strategies

1. **What:** Splitting documents into retrievable units.
2. **Why:** Embeddings and context windows operate on chunks; chunk boundaries affect recall and answer quality.
3. **Problem:** Balances enough context for meaning against precise retrieval and token cost.
4. **Internally:** Fixed-size, recursive, semantic, sentence-window, parent-child, or structure-aware splitting; overlap preserves boundary context.
5. **Components/data flow:** Document → splitter → chunks + metadata → embeddings → index.
6. **Use cases:** Policies, guides, troubleshooting steps, tables, code, transcripts.
7. **Alternatives:** Fixed, recursive, semantic, sentence-window, auto-merging, parent-document, proposition-based.
8. **Trade-offs:** Small chunks retrieve precisely but lack context; large chunks preserve context but dilute similarity and cost more.
9. **In NEXUS:** Compare at least fixed, recursive, semantic, and sentence-window on the same corpus and gold set.
10. **Test/evaluate:** Recall@k, context precision, answer faithfulness, chunk size distribution, latency.
11. **Failures:** Splitting procedures mid-step, orphaned headings, tables broken apart, excessive overlap.
12. **Finding (M4):** fixed, recursive, heading, sentence, structure, sliding-window, parent-child, and embedding-based semantic chunkers are implemented and covered by deterministic tests. Semantic chunking uses the configured embedding provider and raises `ChunkingError` on provider failure; legacy calls with no configured provider use a labeled offline probe. The recursive strategy produced 96 chunks over the 9-document corpus. E-05's live comparison is blocked until live embeddings are available.

## C4. Vector databases and indexing

1. **What:** Storage and indexing systems for high-dimensional vectors with nearest-neighbor search.
2. **Why:** Brute-force similarity over large corpora is too slow.
3. **Problem:** Fast approximate or exact retrieval at scale with metadata filtering.
4. **Internally:** Vectors + payloads; indexes such as HNSW, IVF, or DiskANN; distance metrics; filtering; sharding/replication.
5. **Components/data flow:** Embedding writer → table/collection → index → query vector → top-k → metadata filter → results.
6. **Use cases:** RAG, semantic search, recommendations, deduplication, memory.
7. **Alternatives:** FAISS, pgvector, Pinecone, Weaviate, Qdrant, Milvus, Elasticsearch vectors.
8. **Trade-offs:** Recall vs latency vs memory; operational complexity; filtering performance; vendor lock-in.
9. **In NEXUS:** Postgres + pgvector is the target because it co-locates relational metadata, ACLs, and vectors. Keep FAISS as a local fallback during migration.
10. **Test/evaluate:** Recall@k, QPS, p95 latency, index build time, memory, filter correctness.
11. **Failures:** Index drift, wrong distance metric, stale embeddings, filter leaks, recall collapse after parameter changes.
12. **Finding (M4):** PostgreSQL + pgvector 1.0.0 is running via Docker Compose with `documents`, `document_versions`, `chunks`, `embedding_cache`, and `ingestion_runs`; tenant/ACL indexes and an HNSW cosine index over `vector(1536)` exist. Migration/health and ingestion/search round-trip tests pass. No index benchmark or recall comparison has run; FAISS remains the runtime default.

## C5. Similarity search

1. **What:** Finding the vectors nearest to a query vector.
2. **Why:** It is the core retrieval operation for dense RAG.
3. **Problem:** Surfaces semantically relevant chunks without exact keyword overlap.
4. **Internally:** Normalize (if cosine), compute distance, use exact or approximate index, return top-k with scores.
5. **Components/data flow:** Query → embedding → index search → scores → threshold/filter → results.
6. **Use cases:** KB search, FAQ matching, semantic memory, routing.
7. **Alternatives:** BM25, hybrid, reranking, graph traversal.
8. **Trade-offs:** Dense recall vs exact terminology; top-k vs noise; score calibration varies by model.
9. **In NEXUS:** Start with cosine top-k; add metadata filters and hybrid retrieval later.
10. **Test/evaluate:** Recall@k, MRR, score separation, false-positive rate.
11. **Failures:** Query/document embedding mismatch, unnormalized vectors, cutoff too high/low, ambiguous queries.
12. **Finding (M4):** cosine top-k retrieval with tenant/ACL filters and an explicit zero-hit path is implemented for FAISS, pgvector, and an in-memory test backend. The offline pgvector smoke returned scored hits and correctly excluded the restricted admin document for employee-only ACL. Fake-hash scores prove wiring only; E-04 recall/MRR/nDCG are not measured yet.

## C6. Hybrid search and BM25

1. **What:** Combine lexical retrieval (BM25/TF-IDF) with dense vector retrieval.
2. **Why:** Dense retrieval misses exact IDs, product names, error codes; lexical retrieval misses paraphrases.
3. **Problem:** Improves recall and robustness across query types.
4. **Internally:** Run both retrievers, normalize scores, fuse with weighted sum or reciprocal rank fusion (RRF), then rerank.
5. **Components/data flow:** Query → BM25 + vector → fusion → top-k → optional reranker.
6. **Use cases:** Technical support, error codes, policy IDs, product names, mixed natural-language queries.
7. **Alternatives:** Dense only, lexical only, learned sparse, hybrid + rerank.
8. **Trade-offs:** Better recall but more infrastructure/latency; fusion weights need tuning; score scales differ.
9. **In NEXUS:** Add BM25 to Postgres or a search engine; compare RRF vs weighted fusion.
10. **Test/evaluate:** Recall@k, MRR, nDCG, exact-match queries, latency.
11. **Failures:** Bad fusion weights, duplicate results, lexical dominance, tokenization issues.
12. **Finding pending:** E-07.

## C7. Reranking

1. **What:** A second-stage model reorders candidate passages by relevance to the query.
2. **Why:** First-stage retrieval optimizes recall; reranking improves precision.
3. **Problem:** Reduces context noise and improves answer grounding.
4. **Internally:** Retrieve top-N → cross-encoder or LLM reranker scores query-passage pairs → keep top-k.
5. **Components/data flow:** Retriever → candidate set → reranker → compressed context → generator.
6. **Use cases:** High-stakes Q&A, long documents, ambiguous queries.
7. **Alternatives:** Better embeddings, hybrid search, LLM-based relevance, no reranking.
8. **Trade-offs:** Quality gain vs latency/cost; cross-encoders are slower; LLM rerankers can be inconsistent.
9. **In NEXUS:** Compare a cross-encoder and an LLM reranker on the VPN gold set; keep reranking only if it earns its latency.
10. **Test/evaluate:** nDCG@k, precision@k, answer faithfulness, p95 latency, cost.
11. **Failures:** Reranker domain mismatch, latency spikes, position bias, over-filtering.
12. **Finding pending:** E-08.

## C8. Query rewriting and decomposition

1. **What:** Rewriting reformulates a query for better retrieval; decomposition splits a complex query into sub-questions.
2. **Why:** User language is often ambiguous, conversational, or multi-part.
3. **Problem:** Improves recall and handles compound questions.
4. **Internally:** LLM or rules generate variants/sub-queries; retrieve for each; merge/deduplicate; synthesize.
5. **Components/data flow:** Query → rewriter/decomposer → sub-queries → retrieval → fusion → answer.
6. **Use cases:** “VPN disconnects after sleep on macOS and won’t reconnect” → platform + symptom + step; multi-policy questions.
7. **Alternatives:** HyDE, step-back prompting, query expansion, no rewriting.
8. **Trade-offs:** Better recall vs extra LLM calls/latency; rewriting can drift from user intent; decomposition can fragment context.
9. **In NEXUS:** Add a query analysis node in M5/M6; cache rewrites; evaluate with and without.
10. **Test/evaluate:** Recall@k, sub-query coverage, answer completeness, latency, cost.
11. **Failures:** Intent drift, redundant sub-queries, lost constraints, over-decomposition.
12. **Finding pending:** E-09.

## C9. Sentence-window retrieval

1. **What:** Retrieve a small sentence or chunk, then expand the context around it by a window of neighboring sentences.
2. **Why:** Small units improve matching precision; surrounding text restores meaning.
3. **Problem:** Balances precise retrieval with sufficient context.
4. **Internally:** Index sentences/small chunks with document position; on hit, fetch ±N neighbors from the source.
5. **Components/data flow:** Sentence index → hit → window expansion → context assembly → generation.
6. **Use cases:** Dense policy/guide text, definitions, procedures.
7. **Alternatives:** Parent-document retrieval, auto-merging, larger chunks.
8. **Trade-offs:** Better precision/context balance vs more storage/lookup complexity; window size is a tuning knob.
9. **In NEXUS:** Compare with recursive chunks on procedure-heavy VPN content.
10. **Test/evaluate:** Recall, answer faithfulness, context tokens, latency.
11. **Failures:** Windows cross section boundaries, duplicate context, missing tables.
12. **Finding pending:** E-10.

## C10. Auto-merging retrieval

1. **What:** Retrieve small child chunks, then merge them into a larger parent chunk when enough siblings are retrieved.
2. **Why:** Preserves local precision while reconstructing broader context.
3. **Problem:** Avoids both fragmented answers and oversized chunks.
4. **Internally:** Hierarchical chunks (parent/child); retrieve children; group by parent; merge if threshold met; return parent context.
5. **Components/data flow:** Parent-child index → child hits → grouping → merge → context.
6. **Use cases:** Long guides, structured documents, multi-step procedures.
7. **Alternatives:** Parent-document retrieval, sentence-window, large chunks.
8. **Trade-offs:** Better context vs index complexity and token growth; merge thresholds need tuning.
9. **In NEXUS:** Use document hierarchy from ingestion; compare against sentence-window.
10. **Test/evaluate:** Context precision/recall, tokens, answer completeness.
11. **Failures:** Over-merging, duplicate parents, broken hierarchy, token explosion.
12. **Finding pending:** E-11.

## C11. Context optimization and compression

1. **What:** Selecting, summarizing, deduplicating, or compressing retrieved context before generation.
2. **Why:** More context is not always better; irrelevant text causes distraction and cost.
3. **Problem:** Improves signal-to-noise and fits the model budget.
4. **Internally:** Deduplicate, filter by relevance, extract relevant sentences, summarize, or reorder by importance.
5. **Components/data flow:** Candidates → filter/compress → ordered context → prompt.
6. **Use cases:** Long documents, multi-source retrieval, strict token budgets.
7. **Alternatives:** Reranking, smaller top-k, map-reduce summarization, long-context models.
8. **Trade-offs:** Token/latency savings vs information loss; compression can introduce errors.
9. **In NEXUS:** Measure answer quality with and without compression; never compress away citations.
10. **Test/evaluate:** Faithfulness, completeness, tokens, latency, citation support.
11. **Failures:** Removing critical caveats, losing source attribution, summary hallucination.
12. **Finding pending:** E-12.

## C12. Google OKF vs traditional RAG

1. **What:** Google’s Open Knowledge Format (OKF) is a proposed open format for packaging knowledge so agents and tools can consume it consistently. It is not a retrieval algorithm or a replacement for RAG.
2. **Why:** Enterprise knowledge is fragmented across formats; a common packaging format can improve portability and provenance.
3. **Problem:** Standardizes knowledge representation, metadata, and consumption across agents.
4. **Internally:** Knowledge is represented in a structured, portable format with metadata; consumers can load or query it; retrieval still needs indexing/search.
5. **Components/data flow:** Source knowledge → OKF package → consumer/agent → retrieval or direct context → answer.
6. **Use cases:** Portable enterprise knowledge, agent interoperability, curated support content.
7. **Alternatives:** Markdown, JSON, schema.org, OpenAPI-style specs, traditional document pipelines.
8. **Trade-offs:** Interoperability/provenance vs ecosystem maturity and tooling; packaging does not solve chunking or retrieval quality.
9. **In NEXUS:** Experiment with packaging a subset of VPN knowledge in OKF, then compare retrieval/portability against the existing pipeline.
10. **Test/evaluate:** Ingestion effort, metadata completeness, retrieval quality, interoperability, maintenance cost.
11. **Failures:** Immature tooling, format drift, false assumption that packaging equals grounding.
12. **Finding pending:** E-13.

## C13. Cache-Augmented Generation (CAG)

1. **What:** Precompute or cache knowledge/context so generation can reuse it instead of retrieving every time.
2. **Why:** Repeated queries over stable knowledge can avoid retrieval latency and cost.
3. **Problem:** Speeds up answers for stable,高频 (high-frequency) content and reduces retrieval load.
4. **Internally:** Cache documents/context/answers or KV states; validate freshness; serve on hit; invalidate on change.
5. **Components/data flow:** Query → cache lookup → hit/miss → retrieve/generate → cache write → invalidation.
6. **Use cases:** FAQ, stable policies, repeated support questions, demos.
7. **Alternatives:** Traditional RAG, semantic caching, prompt caching, CDN-style document caching.
8. **Trade-offs:** Latency/cost savings vs staleness and invalidation complexity; cache hits can hide retrieval failures.
9. **In NEXUS:** Prototype for stable FAQs; never cache personalized/account-specific answers without user-scoped keys.
10. **Test/evaluate:** Hit rate, freshness, answer accuracy, latency, cost, invalidation correctness.
11. **Failures:** Stale policy answers, cross-user leakage, cache poisoning, missed invalidation.
12. **Finding pending:** E-14.

## C14. KV cache and its relevance to inference

1. **What:** The KV cache stores attention keys/values for previously processed tokens so generation does not recompute them.
2. **Why:** Autoregressive generation would otherwise be quadratic in sequence length.
3. **Problem:** Reduces latency and compute per generated token.
4. **Internally:** For each layer, cache K/V tensors; reuse for new tokens; manage memory with paging/eviction (e.g., PagedAttention).
5. **Components/data flow:** Prompt prefill → KV cache → decode loop → new token → cache append.
6. **Use cases:** Chat, long prompts, high-throughput serving, prompt caching.
7. **Alternatives:** No cache (slow), recomputation, prefix caching, paged attention.
8. **Trade-offs:** Speed vs GPU memory; long contexts consume cache; cache reuse depends on shared prefixes.
9. **In NEXUS:** Explain the concept in M5; measure prompt-prefix reuse and provider prompt caching in M10.
10. **Test/evaluate:** Time-to-first-token, tokens/sec, memory, cache hit rate, cost.
11. **Failures:** Cache eviction, memory exhaustion, incorrect reuse across requests, provider opacity.
12. **Finding pending:** E-20.

## C15. GraphRAG

1. **What:** Retrieval augmented by a knowledge graph of entities and relationships, often with community summaries.
2. **Why:** Flat chunks miss multi-hop and global relationships.
3. **Problem:** Answers questions that require connecting facts across documents.
4. **Internally:** Extract entities/relations → build graph → community detection/summarization → query graph or combine with vector retrieval → generate.
5. **Components/data flow:** Documents → extraction → graph store → communities → query → subgraph/context → LLM.
6. **Use cases:** “Which teams are affected by the VPN outage and what policy applies?”, root-cause analysis, entity-centric support.
7. **Alternatives:** Vector RAG, hybrid RAG, SQL joins, KAG, manual knowledge maps.
8. **Trade-offs:** Multi-hop reasoning vs extraction cost, graph maintenance, and complexity; can be worse for simple lookups.
9. **In NEXUS:** Narrow experiment on VPN entities (users, devices, errors, policies, tickets); keep optional.
10. **Test/evaluate:** Multi-hop accuracy, context precision, build cost, query latency, maintenance effort.
11. **Failures:** Bad entity extraction, stale graph, over-complex queries, graph/vector mismatch.
12. **Finding pending:** E-15.

## C16. Knowledge-Augmented Generation (KAG)

1. **What:** Combines knowledge graphs/knowledge bases with LLM generation, often with explicit reasoning over structured knowledge.
2. **Why:** Improves factual consistency and domain reasoning beyond unstructured chunks.
3. **Problem:** Bridges structured enterprise knowledge and natural-language answers.
4. **Internally:** Knowledge modeling → retrieval/query over graph or KB → reasoning/validation → generation with provenance.
5. **Components/data flow:** Structured sources → knowledge model → query/retrieval → LLM → answer + evidence.
6. **Use cases:** Policy reasoning, dependency analysis, compliance, expert systems.
7. **Alternatives:** GraphRAG, SQL RAG, rules engines, vector RAG.
8. **Trade-offs:** Precision/explainability vs modeling and maintenance cost.
9. **In NEXUS:** Treat as an experiment alongside GraphRAG; do not make it a core dependency without evidence.
10. **Test/evaluate:** Factual accuracy, reasoning depth, provenance, maintenance cost.
11. **Failures:** Schema drift, incomplete knowledge, brittle queries, over-engineering.
12. **Finding pending:** E-15.

## C17. Agentic RAG and dynamic retrieval

1. **What:** An agent decides whether, where, and how often to retrieve, then assesses whether evidence is sufficient.
2. **Why:** Fixed top-k RAG fails on ambiguous, multi-part, or evolving questions.
3. **Problem:** Adapts retrieval to the query and stops when evidence is adequate.
4. **Internally:** Query analysis → route to source/tool → retrieve → judge sufficiency → refine/re-retrieve → answer with citations.
5. **Components/data flow:** Router, retrievers, sufficiency checker, loop budget, synthesizer, citation layer.
6. **Use cases:** Complex troubleshooting, multi-source support, research, policy questions.
7. **Alternatives:** Single-shot RAG, query decomposition, GraphRAG, human search.
8. **Trade-offs:** Better coverage vs latency/cost/looping; harder evaluation; more failure modes.
9. **In NEXUS:** M6 adds a router and sufficiency loop with hard budgets; compare against single-shot RAG.
10. **Test/evaluate:** Router accuracy, retrieval count, task success, citation support, latency, cost.
11. **Failures:** Over-retrieval, loops, conflicting sources, premature stop, source fixation.
12. **Finding pending:** E-16.

## C18. RAG evaluation

1. **What:** Measuring retrieval and generation quality against a labeled or judge-assisted dataset.
2. **Why:** Retrieval changes are easy to make and hard to judge without metrics.
3. **Problem:** Prevents “it looks better” tuning and catches regressions.
4. **Internally:** Gold queries/chunks/answers → run pipeline → retrieval metrics + answer metrics + human/judge review → compare.
5. **Components/data flow:** Dataset → system run → predictions → metric computation → report → gate.
6. **Use cases:** Chunking, embeddings, hybrid search, reranking, agentic RAG, model changes.
7. **Alternatives:** Human eval only, LLM judge only, A/B tests, online metrics.
8. **Trade-offs:** Labeling cost vs confidence; judge bias; offline vs online gap.
9. **In NEXUS:** Gold set in M4; expand in M9; every retrieval change runs the same suite.
10. **Test/evaluate:** Recall@k, MRR, nDCG, context precision/recall, faithfulness, answer relevance, citation support.
11. **Failures:** Leakage, tiny samples, judge gaming, metric mismatch with user value.
12. **Finding pending:** E-04/E-19.

---

# Part D — Evaluation, Observability, and Debugging

## D1. Agent evaluation

1. **What:** Measuring whether an agent completes tasks correctly, safely, and efficiently.
2. **Why:** Agent behavior is multi-step and probabilistic; output-only checks miss tool and policy failures.
3. **Problem:** Provides evidence for release decisions and regression detection.
4. **Internally:** Scenario dataset → run agent → inspect final answer, trajectory, tool calls, state, cost/latency → score.
5. **Components/data flow:** Dataset, runner, trace capture, graders (rules, judge, human), report.
6. **Use cases:** Tool selection, approvals, multi-turn tasks, recovery, safety.
7. **Alternatives:** Unit tests, output-only eval, human review, online monitoring.
8. **Trade-offs:** Realism vs reproducibility; trajectory grading vs complexity; judge cost.
9. **In NEXUS:** Multi-turn VPN scenarios with expected tools, forbidden tools, consent, citations, and final status.
10. **Test/evaluate:** Task success, tool accuracy, policy compliance, steps/tokens, latency, escalation rate.
11. **Failures:** Brittle expected sequences, false confidence, scenario leakage, non-determinism.
12. **Finding pending:** M9 suite.

## D2. RAG evaluation

See C18. Additional focus: separate retrieval quality from generation quality so a bad answer can be diagnosed.

## D3. Evaluation datasets

1. **What:** Versioned collections of queries, contexts, expected answers, and metadata used for evaluation.
2. **Why:** Metrics are meaningless without representative, stable data.
3. **Problem:** Enables reproducible comparison and regression detection.
4. **Internally:** Define schema → curate cases → label evidence/answers → freeze version → run → review → evolve.
5. **Components/data flow:** Source scenarios → labels → dataset version → eval runner → results.
6. **Use cases:** RAG, agents, safety, approvals, multi-turn conversations.
7. **Alternatives:** Ad-hoc prompts, production sampling, synthetic data.
8. **Trade-offs:** Coverage vs labeling cost; realism vs controllability; dataset staleness.
9. **In NEXUS:** Start with the 3 existing cases, grow to 50+ including adversarial and multi-turn cases.
10. **Test/evaluate:** Coverage matrix, label agreement, leakage checks, pass-rate stability.
11. **Failures:** Tiny samples, ambiguous labels, train/test leakage, overfitting to the judge.
12. **Finding pending:** M9 dataset manifest.

## D4. Automated evaluation

1. **What:** Running evaluations automatically in CI or on a schedule.
2. **Why:** Manual checks do not scale and are skipped under pressure.
3. **Problem:** Catches regressions before release.
4. **Internally:** Trigger → environment → dataset run → metrics → thresholds → pass/fail → report.
5. **Components/data flow:** CI job, model/tool sandbox, eval runner, artifact storage, notification.
6. **Use cases:** Prompt changes, retrieval changes, model upgrades, dependency updates.
7. **Alternatives:** Manual QA, nightly runs, canary/online eval.
8. **Trade-offs:** CI cost/time vs safety; flaky model outputs; threshold tuning.
9. **In NEXUS:** Start with a fast deterministic smoke suite; run full LLM evals on a schedule or release gate.
10. **Test/evaluate:** Runtime, flake rate, regression detection, cost.
11. **Failures:** Flaky judges, API rate limits, stale fixtures, false confidence.
12. **Finding pending:** M9/M11 CI.

## D5. Retrieval metrics

1. **What:** Metrics that measure whether relevant evidence was retrieved and ranked well.
2. **Why:** Generation cannot be grounded if the evidence is missing.
3. **Problem:** Separates retrieval failures from generation failures.
4. **Internally:** Compare retrieved IDs/ranks to gold relevance labels.
5. **Components/data flow:** Query → retrieved list → gold labels → metric computation.
6. **Use cases:** Chunking, embeddings, hybrid search, reranking, index tuning.
7. **Alternatives:** Human relevance judgments, click logs, LLM judges.
8. **Trade-offs:** Label cost; recall vs precision; metric sensitivity to k.
9. **In NEXUS:** Recall@k, MRR, nDCG@10, context precision/recall.
10. **Test/evaluate:** Report per query type and aggregate; inspect failure cases.
11. **Failures:** Incomplete gold labels, duplicate chunks, k too small, metric gaming.
12. **Finding pending:** E-04.

## D6. Answer quality metrics

1. **What:** Metrics for faithfulness, relevance, completeness, and citation support.
2. **Why:** A grounded answer can still be incomplete or off-topic.
3. **Problem:** Measures user value, not just retrieval.
4. **Internally:** Compare answer claims to evidence and question; use rules, judges, or humans.
5. **Components/data flow:** Question + answer + evidence → claim decomposition → judgments → score.
6. **Use cases:** RAG QA, support answers, summaries.
7. **Alternatives:** Exact match, F1, human rating, LLM judge.
8. **Trade-offs:** Judge bias/cost vs human cost; semantic metrics vs exact-match simplicity.
9. **In NEXUS:** Use a rubric with explicit evidence and human calibration; never rely on one judge score alone.
10. **Test/evaluate:** Faithfulness, relevance, completeness, citation support, judge-human agreement.
11. **Failures:** Verbose answers scoring well, judge rewarding style, missing caveats.
12. **Finding pending:** M9.

## D7. Hallucination detection

1. **What:** Identifying claims not supported by evidence or reality.
2. **Why:** Fluent wrong answers are the highest-risk failure in support.
3. **Problem:** Enables abstention, correction, or escalation.
4. **Internally:** Claim extraction → evidence retrieval → entailment/consistency check → label → aggregate.
5. **Components/data flow:** Answer → claims → evidence → NLI/LLM judge/rules → score → action.
6. **Use cases:** Policy answers, ticket/account claims, citations, compliance.
7. **Alternatives:** Human review, self-consistency, external fact-checking, abstention.
8. **Trade-offs:** Detection cost vs risk; false positives reduce helpfulness; adversarial claims are hard.
9. **In NEXUS:** E-19 builds a labeled set; deterministic guards block unsupported ticket/account claims; judge checks grounding.
10. **Test/evaluate:** Precision/recall of detection, false-positive rate, latency, cost.
11. **Failures:** Missing evidence, judge collusion, claims that are technically true but misleading.
12. **Finding pending:** E-19.

## D8. LangSmith

1. **What:** A platform for tracing, evaluating, and monitoring LLM applications.
2. **Why:** Agent failures are hard to reproduce from logs alone.
3. **Problem:** Correlates prompts, outputs, tool calls, latency, and eval results.
4. **Internally:** Instrumented runs send traces/spans to a project; datasets and evaluators compare experiments.
5. **Components/data flow:** App → tracer → project → trace/eval UI → comparison.
6. **Use cases:** Debugging, regression comparison, prompt iteration, production monitoring.
7. **Alternatives:** OpenTelemetry + custom dashboards, Langfuse, Arize Phoenix, W&B Weave.
8. **Trade-offs:** Insight vs cost/data residency; vendor lock-in; trace volume.
9. **In NEXUS:** Optional locally, required for M9; redact secrets/PII; correlate request/turn IDs.
10. **Test/evaluate:** Trace completeness, correlation, eval reproducibility, overhead.
11. **Failures:** Missing spans, oversized payloads, leaked secrets, sampling gaps.
12. **Finding pending:** M9 live trace.

## D9. Tracing and execution monitoring

1. **What:** Recording the path and timing of a request across models, tools, retrieval, and graph nodes.
2. **Why:** Supports debugging, performance analysis, and audit.
3. **Problem:** Makes opaque agent behavior inspectable.
4. **Internally:** Spans with parent/child relationships, attributes, events, status; exported to a backend.
5. **Components/data flow:** Instrumentation → spans → collector → storage → UI/alerts.
6. **Use cases:** Latency breakdown, failed tool calls, loop detection, cost attribution.
7. **Alternatives:** Logs only, metrics only, APM tools.
8. **Trade-offs:** Visibility vs overhead/cost; sensitive data in traces.
9. **In NEXUS:** M0 generates `req_*`/`turn_*` IDs at the web/CLI boundary, carries them into `run_config` metadata and SSE payloads, and emits one JSON `turn_completed` record with latency and token totals (`support_agent/observability.py`). LangSmith arrives in M9; OpenTelemetry/metrics in M11.
10. **Test/evaluate:** Span coverage, latency overhead, trace completeness, redaction.
11. **Failures:** Missing context propagation, sampling bias, PII leakage.
12. **Finding (M0):** Scripted/offline tests report zero tokens but keep the same log shape; live E-00 produced 38,542 tokens across three cases and exposed provider 503/504 outages that local logs could correlate by `turn_id`.

## D10. Debugging agent workflows

1. **What:** A systematic process to find root causes in multi-step agent behavior.
2. **Why:** Agents fail through interactions, not just isolated functions.
3. **Problem:** Reduces guesswork and prevents recurring bugs.
4. **Internally:** Reproduce → capture trace/state → locate first divergence → form hypothesis → isolate → fix → regression test.
5. **Components/data flow:** Input, state snapshot, trace, tool logs, expected vs actual, test case.
6. **Use cases:** Wrong tool, bad retrieval, loop, policy bypass, latency spike.
7. **Alternatives:** Print debugging, unit tests only, replay harness.
8. **Trade-offs:** Trace detail vs overhead; reproducibility vs production variability.
9. **In NEXUS:** Use `DEBUGGING.md` runbooks, deterministic fixtures, and state snapshots.
10. **Test/evaluate:** Mean time to diagnosis, regression recurrence, test coverage of failure.
11. **Failures:** Non-reproducible prompts, hidden state, missing logs, redaction removing needed context.
12. **Finding pending:** Every milestone adds runbooks.

## D11. Failure analysis and taxonomy

1. **What:** Classifying failures by cause and impact, then prioritizing fixes.
2. **Why:** Prevents treating every bad answer as “the model.”
3. **Problem:** Turns incidents into actionable engineering work.
4. **Internally:** Collect cases → label failure type → root cause → frequency/severity → fix → verify.
5. **Components/data flow:** Eval failures + production incidents → taxonomy → backlog → regression tests.
6. **Use cases:** Retrieval misses, tool errors, policy violations, latency, hallucinations.
7. **Alternatives:** Ad-hoc bug lists, only aggregate scores.
8. **Trade-offs:** Granularity vs effort; labels drift.
9. **In NEXUS:** Taxonomy: retrieval, grounding, planning, tool, policy, memory, performance, security, UX.
10. **Test/evaluate:** Failure distribution, recurrence rate, time to fix.
11. **Failures:** Mislabeling, fixing symptoms, ignoring rare high-severity cases.
12. **Finding pending:** M9 report.

## D12. Regression testing

1. **What:** Re-running fixed tests after changes to ensure behavior does not degrade.
2. **Why:** Prompts, models, and retrieval changes have non-local effects.
3. **Problem:** Catches unintended breakage.
4. **Internally:** Versioned fixtures + expected behaviors + automated runner + thresholds.
5. **Components/data flow:** Change → test suite → pass/fail → report → block/allow release.
6. **Use cases:** Prompt edits, model swaps, chunking changes, tool changes.
7. **Alternatives:** Manual QA, canary releases, online monitoring.
8. **Trade-offs:** Coverage vs runtime/flakiness; exact assertions vs probabilistic outputs.
9. **In NEXUS:** Keep deterministic unit tests; add LLM eval suite with tolerant graders.
10. **Test/evaluate:** Pass rate, flake rate, coverage, time.
11. **Failures:** Brittle expectations, stale fixtures, false confidence.
12. **Finding pending:** M9/M11.

## D13. Benchmarking

1. **What:** Comparing systems under controlled conditions on quality, latency, cost, and reliability.
2. **Why:** Architecture decisions need evidence.
3. **Problem:** Prevents hype-driven choices.
4. **Internally:** Freeze workload/hardware → run variants → measure → repeat → report uncertainty.
5. **Components/data flow:** Benchmark spec → runner → metrics → results → decision.
6. **Use cases:** Frameworks, models, retrievers, caches, providers.
7. **Alternatives:** Microbenchmarks, production A/B, vendor benchmarks.
8. **Trade-offs:** Control vs realism; cost/time; hardware variance.
9. **In NEXUS:** Shared VPN benchmark for frameworks, RAG, models, and providers.
10. **Test/evaluate:** Reproducibility, statistical uncertainty, cost, p50/p95.
11. **Failures:** Cherry-picking, different prompts, warm/cold cache confusion, hardware mismatch.
12. **Finding pending:** E-02/E-16/E-25.

---

# Part E — LLM Performance and Optimization

## E1. KV cache and prompt caching

1. **What:** KV cache avoids recomputing attention for prior tokens. Prompt caching reuses processed prefixes across requests.
2. **Why:** Long system prompts and multi-turn chats repeat tokens.
3. **Problem:** Reduces time-to-first-token and compute cost.
4. **Internally:** Provider stores prefix KV state keyed by content; subsequent requests with the same prefix hit the cache; eviction/TTL applies.
5. **Components/data flow:** Prompt prefix → cache lookup → hit/miss → prefill/decode → response.
6. **Use cases:** Chat, RAG with stable instructions, repeated evaluations.
7. **Alternatives:** Shorter prompts, no cache, local vLLM prefix caching.
8. **Trade-offs:** Savings vs cache invalidation/staleness; provider-specific behavior; privacy of cached content.
9. **In NEXUS:** Measure stable-prefix caching for planner/judge prompts; never cache user-specific secrets across users.
10. **Test/evaluate:** Cache hit rate, TTFT, cost, answer equivalence.
11. **Failures:** Cache misses from prompt reordering, silent provider changes, stale content.
12. **Finding pending:** E-20.

## E2. Quantization

1. **What:** Reducing model weight/activation precision (e.g., FP16 → INT8/INT4) to save memory and increase throughput.
2. **Why:** Smaller precision lowers GPU memory and can improve speed.
3. **Problem:** Makes local/large-model serving more affordable.
4. **Internally:** Post-training quantization or quantization-aware training; scales/zero-points; kernels optimized for low precision.
5. **Components/data flow:** Model → quantizer → quantized weights → inference engine → output.
6. **Use cases:** Local inference, cost reduction, edge deployment.
7. **Alternatives:** Smaller model, distillation, pruning, GPU upgrade.
8. **Trade-offs:** Memory/speed vs quality degradation; hardware/kernel support; evaluation needed.
9. **In NEXUS:** Run a practical local model comparison if hardware permits; otherwise document constraints honestly.
10. **Test/evaluate:** Quality delta, memory, tokens/sec, latency, cost.
11. **Failures:** Quality collapse on structured output, unsupported kernels, benchmark mismatch.
12. **Finding pending:** E-21.

## E3. vLLM and PagedAttention

1. **What:** vLLM is a high-throughput inference server; PagedAttention manages KV cache in non-contiguous blocks.
2. **Why:** Naive KV allocation wastes GPU memory and limits batch size.
3. **Problem:** Improves throughput and memory efficiency for serving.
4. **Internally:** Continuous batching, paged KV blocks, scheduler, attention kernels, OpenAI-compatible API.
5. **Components/data flow:** Request → scheduler → prefill → paged KV cache → decode → stream.
6. **Use cases:** Self-hosted models, high concurrency, cost control.
7. **Alternatives:** Managed APIs, TensorRT-LLM, TGI, Ollama for local dev.
8. **Trade-offs:** Operational complexity/GPU cost vs control/throughput; model support varies.
9. **In NEXUS:** M10 experiment if hardware is available; otherwise use managed APIs and explain the trade-off.
10. **Test/evaluate:** Throughput, TTFT, p95 latency, GPU memory, cost per 1k tokens.
11. **Failures:** OOM, scheduling starvation, model incompatibility, cold starts.
12. **Finding pending:** E-22.

## E4. Inference optimization, throughput, and concurrency

1. **What:** Techniques to maximize useful output per unit of compute/time, including batching, caching, quantization, and scheduling.
2. **Why:** Production cost and user experience depend on it.
3. **Problem:** Balances latency, throughput, and quality.
4. **Internally:** Continuous batching, speculative decoding, kernel optimization, parallelism, autoscaling.
5. **Components/data flow:** Requests → queue/scheduler → model workers → responses → metrics.
6. **Use cases:** Multi-user chat, batch evaluation, ingestion.
7. **Alternatives:** Managed APIs, horizontal scaling, smaller models.
8. **Trade-offs:** Throughput vs latency; batching vs fairness; cost vs quality.
9. **In NEXUS:** Load-test the API; measure p50/p95, tokens/sec, error rate; optimize the slowest span.
10. **Test/evaluate:** Throughput, latency percentiles, concurrency limits, cost.
11. **Failures:** Queueing, rate limits, thundering herd, cold starts.
12. **Finding pending:** E-23.

## E5. Latency, tokens, and cost optimization

1. **What:** Reducing end-to-end response time and token/cost footprint without unacceptable quality loss.
2. **Why:** Support users abandon slow answers; budgets are finite.
3. **Problem:** Makes the system usable and sustainable.
4. **Internally:** Profile spans → reduce prompt size → cache → stream → parallelize → choose models → cap loops.
5. **Components/data flow:** Trace → bottleneck → change → measure → compare.
6. **Use cases:** Chat, RAG, judge loops, batch ingestion.
7. **Alternatives:** Bigger model, smaller model, caching, retrieval tuning, async.
8. **Trade-offs:** Quality vs speed/cost; caching vs freshness; streaming vs completeness.
9. **In NEXUS:** Define SLOs after M0 baseline; optimize the largest contributor, not the most fashionable.
10. **Test/evaluate:** TTFT, p95, tokens/request, cost/success, quality gate.
11. **Failures:** Optimizing a non-bottleneck, hidden retries, prompt bloat, cache misses.
12. **Finding pending:** E-24.

## E6. Model selection and trade-offs

1. **What:** Choosing models by quality, latency, cost, context, tool use, safety, and availability.
2. **Why:** No single model is best for every task.
3. **Problem:** Matches model capability to task criticality and budget.
4. **Internally:** Define task suite → run candidates → compare quality/latency/cost → choose per task.
5. **Components/data flow:** Model registry → routing policy → eval → decision.
6. **Use cases:** Cheap routing/rewrite vs strong final answer; judge model; embedding model.
7. **Alternatives:** One model everywhere, cascade, ensemble, fine-tuned small model.
8. **Trade-offs:** Quality vs cost/latency; vendor lock-in; operational complexity.
9. **In NEXUS:** Use a model matrix; allow task-specific models behind a provider interface.
10. **Test/evaluate:** Task success, structured-output validity, p95, cost, safety.
11. **Failures:** Benchmark overfitting, version drift, rate limits, region availability.
12. **Finding pending:** M10 model matrix.

---

# Part F — Backend, Infrastructure, and Deployment

## F1. Python application architecture

1. **What:** Organizing Python code into cohesive modules with clear interfaces and dependency direction.
2. **Why:** Prevents a demo script from becoming an unmaintainable monolith.
3. **Problem:** Makes change, testing, and deployment safer.
4. **Internally:** Layers (API, application, domain, infrastructure), dependency injection, typed interfaces, configuration.
5. **Components/data flow:** Request → API → service → domain/tools/retrieval → repository/provider → response.
6. **Use cases:** Backend services, agent runtimes, data pipelines.
7. **Alternatives:** Single script, microservices, serverless functions.
8. **Trade-offs:** Structure vs ceremony; monolith simplicity vs service isolation.
9. **In NEXUS:** Modular monolith: `api`, `agent`, `retrieval`, `tools`, `policy`, `persistence`, `providers`, `eval`, `observability`.
10. **Test/evaluate:** Import boundaries, unit tests, dependency graph, change lead time.
11. **Failures:** Circular imports, hidden globals, business logic in routes, config sprawl.
12. **Finding pending:** M11 refactor review.

## F2. FastAPI and REST APIs

1. **What:** A typed Python web framework for HTTP APIs with automatic OpenAPI docs.
2. **Why:** Provides validation, async support, and a clean contract for the frontend.
3. **Problem:** Exposes the agent safely and consistently.
4. **Internally:** Routes → dependency injection → request models → handlers → response/stream.
5. **Components/data flow:** Client → HTTP/SSE → validation → service → response.
6. **Use cases:** Chat, sessions, health, admin, evaluation.
7. **Alternatives:** Flask, Django, gRPC, GraphQL.
8. **Trade-offs:** Simplicity vs feature depth; async complexity; streaming support.
9. **In NEXUS:** Keep current endpoints; add versioning, auth, idempotency keys, and OpenAPI contract tests.
10. **Test/evaluate:** Contract tests, schema validation, error codes, load tests.
11. **Failures:** Breaking schema changes, unbounded payloads, missing timeouts, leaked errors.
12. **Finding pending:** M11.

## F3. Database design

1. **What:** Schema, constraints, indexes, transactions, and migrations for persistent data.
2. **Why:** State, tickets, documents, evaluations, and audit need durability and integrity.
3. **Problem:** Provides consistent, queryable storage.
4. **Internally:** Normalized relational tables + JSON where appropriate + vector columns + indexes + migrations.
5. **Components/data flow:** Service → repository → transaction → database → result.
6. **Use cases:** Users, conversations, messages, citations, tickets, documents, chunks, approvals, eval runs.
7. **Alternatives:** SQLite, Postgres, document DB, graph DB.
8. **Trade-offs:** Normalization vs query simplicity; migrations vs downtime; vector index tuning.
9. **In NEXUS:** Postgres + pgvector; SQLite for tests/local fallback; explicit migrations; tenant/ACL columns.
10. **Test/evaluate:** Migration tests, constraint tests, query plans, backup/restore.
11. **Failures:** Missing indexes, N+1 queries, migration drift, orphaned rows, ACL leaks.
12. **Finding pending:** M11 schema review.

## F4. Asynchronous processing

1. **What:** Offloading long-running work from the request path.
2. **Why:** Ingestion, evaluation, and large reports can exceed HTTP timeouts.
3. **Problem:** Keeps the chat responsive and work reliable.
4. **Internally:** Queue/task worker, job status, retries, idempotency, dead-letter handling.
5. **Components/data flow:** API → enqueue → worker → status/result → client poll/stream.
6. **Use cases:** Document ingestion, reindexing, batch eval, report generation.
7. **Alternatives:** Background tasks, Celery/RQ, cloud queues, synchronous calls.
8. **Trade-offs:** Complexity vs responsiveness; eventual consistency; duplicate jobs.
9. **In NEXUS:** Use a lightweight job mechanism first; add a queue only when measured.
10. **Test/evaluate:** Job success, retry behavior, latency, duplicate prevention.
11. **Failures:** Lost jobs, poison messages, unbounded retries, stale status.
12. **Finding pending:** M11.

## F5. Docker and containerization

1. **What:** Packaging the app and dependencies into reproducible images.
2. **Why:** Eliminates “works on my machine” and enables deployment.
3. **Problem:** Consistent runtime across local, CI, and cloud.
4. **Internally:** Multi-stage build, pinned base image, non-root user, healthcheck, small context, secrets injected at runtime.
5. **Components/data flow:** Source → build → image → registry → runtime.
6. **Use cases:** Backend, frontend, local Compose, CI.
7. **Alternatives:** Virtualenv, serverless buildpacks, Nix.
8. **Trade-offs:** Image size/build time vs reproducibility; container security.
9. **In NEXUS:** Separate backend/frontend images; Compose for Postgres/Redis/Neo4j as needed.
10. **Test/evaluate:** Build reproducibility, image scan, startup time, healthcheck.
11. **Failures:** Secrets baked into layers, huge images, architecture mismatch.
12. **Finding pending:** M11.

## F6. Cloud deployment (GCP Cloud Run)

1. **What:** Running containerized services on a managed serverless platform.
2. **Why:** Avoids infrastructure management for a small team.
3. **Problem:** Provides scaling, TLS, and deployment with modest ops.
4. **Internally:** Container → service revision → traffic → autoscaling → logs/metrics.
5. **Components/data flow:** CI → image registry → Cloud Run → managed DB/secrets → users.
6. **Use cases:** NEXUS API and frontend.
7. **Alternatives:** GKE, VM, App Engine, AWS ECS/Lambda, Azure Container Apps.
8. **Trade-offs:** Simplicity vs cold starts/limits; vendor lock-in; persistent connection constraints.
9. **In NEXUS:** Deploy API + frontend; use managed Postgres; keep WebSocket/SSE constraints in mind.
10. **Test/evaluate:** Cold start, p95, scaling, rollback, cost.
11. **Failures:** Timeout limits, SSE buffering, DB connection exhaustion.
12. **Finding pending:** M11.

## F7. Resilience, retries, and timeouts

1. **What:** Designing for partial failure with bounded retries, timeouts, circuit breakers, and fallbacks.
2. **Why:** LLMs, tools, and networks fail.
3. **Problem:** Prevents one dependency from taking down the request or causing duplicate side effects.
4. **Internally:** Classify errors → retry only safe/idempotent operations → backoff+jitter → timeout → fallback/escalate.
5. **Components/data flow:** Call → policy → attempt → failure → backoff/fallback → result.
6. **Use cases:** Gemini 429/5xx, tool timeouts, DB failover.
7. **Alternatives:** No retries, infinite retries, manual intervention.
8. **Trade-offs:** Resilience vs latency/duplicate risk; retries can amplify overload.
9. **In NEXUS:** Never retry side-effect tools without idempotency keys; retry read-only calls with jitter; surface terminal states.
10. **Test/evaluate:** Chaos tests, duplicate rate, timeout rate, recovery time.
11. **Failures:** Retry storms, duplicate tickets, masked failures, long tail latency.
12. **Finding pending:** M11.

## F8. Logging, monitoring, and cost management

1. **What:** Structured logs, metrics, traces, alerts, and budget controls.
2. **Why:** You cannot operate or optimize what you cannot see.
3. **Problem:** Detects incidents, regressions, and cost spikes.
4. **Internally:** Correlation IDs, log levels, metrics (counters/histograms), dashboards, alerts, budgets.
5. **Components/data flow:** App → logs/metrics/traces → backend → dashboard/alert.
6. **Use cases:** Debugging, SLOs, capacity, cost attribution.
7. **Alternatives:** Print logs, APM, managed observability.
8. **Trade-offs:** Visibility vs cost/PII risk; sampling vs completeness.
9. **In NEXUS:** Request/turn IDs, token/cost metrics, p95 latency, error rate, budget alerts.
10. **Test/evaluate:** Log coverage, alert accuracy, cost per task, redaction.
11. **Failures:** Noisy logs, missing correlation, PII leakage, alert fatigue.
12. **Finding pending:** M11.

## F9. Provider abstraction (Gemini, Bedrock, Azure OpenAI, Vertex AI)

1. **What:** Interfaces that isolate model/cloud-specific APIs from application logic.
2. **Why:** Models and providers change; lock-in is expensive.
3. **Problem:** Enables swapping providers without rewriting the graph.
4. **Internally:** Adapter interfaces for chat, embeddings, reranking, tracing; normalized request/response/error types; capability flags.
5. **Components/data flow:** Domain → provider interface → adapter → cloud API → normalized result.
6. **Use cases:** Cost/quality routing, regional compliance, failover.
7. **Alternatives:** Direct SDK calls, gateway/proxy, LiteLLM.
8. **Trade-offs:** Abstraction vs lowest-common-denominator features; testing burden.
9. **In NEXUS:** Define interfaces in M2/M11; implement Gemini first, then Bedrock/Azure/Vertex adapters with contract tests.
10. **Test/evaluate:** Contract tests, feature parity, latency/cost, error mapping.
11. **Failures:** Leaky abstractions, unsupported features, inconsistent tool calling.
12. **Finding pending:** E-25.

---

# Part G — Security, Privacy, and Governance

## G1. Document-level access control (ACL)

1. **What:** Restricting retrieval and answers to documents a user is authorized to see.
2. **Why:** Enterprise knowledge contains role-restricted policies, HR, security, and customer data.
3. **Problem:** Prevents data leakage through retrieval or citations.
4. **Internally:** ACL metadata on documents/chunks; identity/roles at query time; mandatory filters in every retrieval path; post-filter verification.
5. **Components/data flow:** User identity → authorization service → ACL filter → retrieval → answer/citation.
6. **Use cases:** HR/security runbooks, tenant isolation, department-specific docs.
7. **Alternatives:** Separate indexes per tenant, row-level security, pre-filtered collections.
8. **Trade-offs:** Security vs recall/complexity; filter performance; stale ACLs.
9. **In NEXUS:** ACL tags in ingestion; enforce at query time in Postgres; test with adversarial users.
10. **Test/evaluate:** Leak tests, filter correctness, latency, ACL update propagation.
11. **Failures:** Missing filter on one code path, cached results crossing users, citations leaking titles.
12. **Finding pending:** M12.

## G2. Authentication and authorization

1. **What:** Verifying identity (authN) and permissions (authZ).
2. **Why:** The API must not be open to anonymous users in production.
3. **Problem:** Ensures only authorized users can access sessions, tools, and data.
4. **Internally:** Identity provider/OIDC, sessions/tokens, roles/scopes, policy checks on every route and tool.
5. **Components/data flow:** Login → token/session → request → auth middleware → authorization → handler.
6. **Use cases:** Employee support portal, admin console, tenant access.
7. **Alternatives:** API keys, OAuth/OIDC, SSO, mTLS.
8. **Trade-offs:** Security/compliance vs UX and integration effort.
9. **In NEXUS:** Add OIDC/SSO-compatible auth in M12; map roles to tools and document ACLs.
10. **Test/evaluate:** Auth bypass tests, role matrix, session expiry, audit.
11. **Failures:** Broken object-level authorization, token leakage, overbroad roles.
12. **Finding pending:** M12.

## G3. Prompt injection

1. **What:** Malicious instructions in user input or retrieved content that try to override system policy.
2. **Why:** RAG and tools expand the attack surface; documents can contain adversarial text.
3. **Problem:** Prevents policy bypass, data exfiltration, and unsafe tool use.
4. **Internally:** Treat retrieved content as untrusted; separate instructions from data; allowlist tools; validate outputs; least privilege; human approval.
5. **Components/data flow:** Input/document → sanitizer/classifier → prompt isolation → policy guard → tool authorization → output filter.
6. **Use cases:** Public docs, tickets, email, web content, multi-tenant knowledge bases.
7. **Alternatives:** Prompt-only defenses, content filters, sandboxing, no tools.
8. **Trade-offs:** Defense depth vs usability/false positives; no single defense is sufficient.
9. **In NEXUS:** Red-team suite in M12; least-privilege tools; approval for sensitive actions; never expose secrets in prompts.
10. **Test/evaluate:** Attack success rate, false-positive rate, tool-policy violations.
11. **Failures:** Indirect injection via documents, tool-output injection, jailbreaks, data exfiltration.
12. **Finding pending:** M12.

## G4. Data leakage

1. **What:** Unauthorized exposure of secrets, PII, proprietary knowledge, or system prompts.
2. **Why:** LLM apps aggregate data and can leak it through answers, logs, traces, or errors.
3. **Problem:** Protects users, company, and compliance posture.
4. **Internally:** Data classification, minimization, redaction, ACLs, output filters, secure logging, tenant isolation.
5. **Components/data flow:** Data source → classification → prompt/context → model → output → logs/traces.
6. **Use cases:** Support transcripts, account data, internal docs.
7. **Alternatives:** DLP tools, manual review, air-gapped models.
8. **Trade-offs:** Protection vs utility/debuggability; redaction vs trace usefulness.
9. **In NEXUS:** Redact secrets/PII in logs; never send frontend secrets; scope retrieval by ACL; review traces.
10. **Test/evaluate:** DLP tests, bundle scans, trace inspection, canary secrets.
11. **Failures:** Secrets in prompts, verbose errors, cross-tenant cache, citation titles.
12. **Finding pending:** M12.

## G5. Secure tool execution

1. **What:** Ensuring tools run only with valid authorization, validated inputs, least privilege, and audit.
2. **Why:** Tools can mutate tickets, accounts, and external systems.
3. **Problem:** Prevents unauthorized or duplicate side effects.
4. **Internally:** Tool registry with permissions; schema validation; policy checks; idempotency keys; sandbox/timeouts; audit log.
5. **Components/data flow:** Model call → validator → policy → approval → executor → audit → result.
6. **Use cases:** Ticket creation, VPN provisioning, refunds, data deletion.
7. **Alternatives:** Prompt-only guards, human-only execution, sandboxed plugins.
8. **Trade-offs:** Safety vs friction/latency; over-restriction vs utility.
9. **In NEXUS:** Keep deterministic guards; add durable idempotency and approvals; log every side effect.
10. **Test/evaluate:** Unauthorized-call tests, duplicate tests, timeout tests, audit completeness.
11. **Failures:** Confused deputy, argument injection, replay, approval bypass.
12. **Finding pending:** M7/M12.

## G6. Guardrails

1. **What:** Input/output policies that constrain behavior (topic, safety, PII, tool use).
2. **Why:** Models can produce unsafe or off-policy content.
3. **Problem:** Adds a policy layer independent of model goodwill.
4. **Internally:** Input classifiers, allowlists, output filters, schema validation, refusal/escalation paths.
5. **Components/data flow:** Input → guard → model → output guard → response/action.
6. **Use cases:** Enterprise support, regulated content, brand safety.
7. **Alternatives:** Prompt-only rules, human review, fine-tuning.
8. **Trade-offs:** Safety vs false positives/helpfulness; maintenance.
9. **In NEXUS:** Deterministic business guards first; add classifiers/filters only with measured need.
10. **Test/evaluate:** Violation rate, false-positive rate, bypass tests.
11. **Failures:** Overblocking, bypass through paraphrase, inconsistent policy.
12. **Finding pending:** M12.

## G7. Sensitive data handling, privacy, and compliance

1. **What:** Classifying, minimizing, redacting, retaining, and deleting sensitive data appropriately.
2. **Why:** Support data includes identities, account details, and possibly regulated data.
3. **Problem:** Meets privacy obligations and reduces breach impact.
4. **Internally:** Data inventory, classification, purpose limitation, retention policy, deletion, access logs, DLP.
5. **Components/data flow:** Collection → classification → storage → use → retention/deletion → audit.
6. **Use cases:** Employee support, PII, GDPR/CCPA-style obligations.
7. **Alternatives:** Avoid collecting data, anonymize, on-prem models.
8. **Trade-offs:** Compliance vs analytics/debugging; retention vs audit needs.
9. **In NEXUS:** Document policy; redact logs; minimize prompt data; define retention; support deletion.
10. **Test/evaluate:** Data inventory completeness, deletion tests, DLP, audit.
11. **Failures:** Hidden copies in traces/caches, over-retention, missing consent.
12. **Finding pending:** M12.

## G8. Responsible AI and permission boundaries

1. **What:** Designing AI systems with accountability, fairness, transparency, and bounded authority.
2. **Why:** Enterprise AI affects people and operations.
3. **Problem:** Builds trust and reduces harms.
4. **Internally:** Human oversight, explainability, eval for bias/safety, permission boundaries, incident response.
5. **Components/data flow:** Policy → design → eval → approval → monitoring → incident review.
6. **Use cases:** Support decisions, account actions, escalations.
7. **Alternatives:** Ad-hoc governance, post-hoc review.
8. **Trade-offs:** Governance vs speed; documentation vs agility.
9. **In NEXUS:** Approval for sensitive actions; audit; clear escalation; document limitations; no hidden autonomy.
10. **Test/evaluate:** Policy compliance, approval rate, incident review, user feedback.
11. **Failures:** Rubber-stamp approvals, unclear accountability, automation bias.
12. **Finding pending:** M12.

---

# Part H — Frontend and User Experience

## H1. React + TypeScript enterprise chat

1. **What:** A component-based frontend with static typing and a modern build tool.
2. **Why:** The current vanilla prototype cannot meet the enterprise UI, maintainability, and accessibility requirements.
3. **Problem:** Provides a polished, testable, responsive chat product.
4. **Internally:** Components, typed API client, state management, streaming hook, routing, design system.
5. **Components/data flow:** UI → API client → SSE → state → components → user.
6. **Use cases:** Support chat, citations, approvals, history, admin.
7. **Alternatives:** Vanilla JS, Vue, Svelte, server-rendered UI.
8. **Trade-offs:** Build complexity vs maintainability/type safety; bundle size; learning curve.
9. **In NEXUS:** React + TypeScript + Vite with custom CSS design tokens; Tailwind deferred. Preserve vanilla UI as fallback until parity.
10. **Test/evaluate:** Typecheck, unit/component tests, build size, accessibility, browser tests.
11. **Failures:** State races, stale closures, XSS, hydration issues, bundle bloat.
12. **Finding (M3):** The shell builds cleanly (35 modules, 82.08 kB gzip JS) and passes live-turn, retry, history, and mobile smoke checks. Vanilla remains the fallback; a full accessibility audit is U3.

## H2. Streaming responses and activity events

1. **What:** Delivering partial responses/events over SSE or WebSocket instead of waiting for the full answer.
2. **Why:** Perceived latency and transparency.
3. **Problem:** Keeps users informed during multi-step agent work.
4. **Internally:** Server streams events; client parses incrementally; UI updates message/activity state; handles reconnect/errors.
5. **Components/data flow:** Agent → event serializer → SSE → client parser → UI.
6. **Use cases:** Token streaming, tool events, approval waits, progress.
7. **Alternatives:** Polling, long polling, WebSocket, full-response JSON.
8. **Trade-offs:** Complexity vs UX; proxy buffering; reconnect semantics; ordering.
9. **In NEXUS:** Keep SSE; add true token streaming where the provider supports it; define a stable event schema. M3 emits `status`, `plan`, `tool`, `evaluation`, `correction`, and terminal events with a versioned `activity` array.
10. **Test/evaluate:** Time-to-first-token, event ordering, reconnect, error handling, proxy compatibility.
11. **Failures:** Buffered streams, lost events, duplicate messages, partial JSON.
12. **Finding (M3):** Event-level streaming works end to end; abort/retry is verified. Token-level streaming and automatic resume remain future work.

## H3. Citations and provenance UX

1. **What:** Showing which documents/passages support an answer, with links and context.
2. **Why:** Trust and auditability.
3. **Problem:** Lets users verify answers and understand uncertainty.
4. **Internally:** Backend returns structured citations; frontend renders source cards, snippets, page/section, and confidence/grounding status.
5. **Components/data flow:** Retrieval → citation objects → answer → UI source panel.
6. **Use cases:** Policy Q&A, troubleshooting, compliance.
7. **Alternatives:** Inline footnotes, side panel, hover cards, downloadable evidence.
8. **Trade-offs:** Transparency vs clutter; stale links; too many citations.
9. **In NEXUS:** The M4 citation contract is implemented end to end; UI source cards exist in both clients; cite-accuracy evaluation follows with live E-04/E-05.
10. **Test/evaluate:** Citation support rate, link correctness, user comprehension.
11. **Failures:** Wrong source, dead link, citation without claim, over-citation.
12. **Finding (M4):** citations are backend-derived from retrieved chunks and appear in tool results, the final SSE payload, and stored history; both UIs render title/section/page/snippet/score. Dedupe and zero-hit behavior are tested. Citation persistence is query-time only until M7, and live citation accuracy is not yet measured.

## H4. Friendly agent activity

1. **What:** Human-readable progress indicators for planning, retrieval, analysis, and tool use.
2. **Why:** Users should understand what is happening without seeing raw logs or chain-of-thought.
3. **Problem:** Builds trust and reduces perceived latency.
4. **Internally:** Backend emits semantic activity events; frontend maps them to labels/icons; no raw prompts or internal IDs.
5. **Components/data flow:** Node/tool event → activity mapper → UI timeline.
6. **Use cases:** “Searching internal VPN documentation”, “Creating a support ticket”.
7. **Alternatives:** Spinner only, raw logs, no activity.
8. **Trade-offs:** Transparency vs information overload; hiding too much vs exposing internals.
9. **In NEXUS:** Use the existing event translation as a baseline; add citation/approval events. M3 adds a versioned activity contract and friendly timeline/tool cards.
10. **Test/evaluate:** Event accuracy, user comprehension, no sensitive leakage.
11. **Failures:** Misleading labels, stuck indicators, duplicate events.
12. **Finding (M3):** Real backend steps render as Planning/Searching/Evaluating/Verified; raw prompts and chain-of-thought are not exposed. Source names and approval waits remain M4/M7.

## H5. Conversation history and session continuity

1. **What:** Persisting and displaying past turns and agent state.
2. **Why:** Support conversations are multi-turn; refresh/restart should not lose context.
3. **Problem:** Provides continuity and auditability.
4. **Internally:** Durable thread/checkpoint store; conversation list; message history; access control.
5. **Components/data flow:** Session → DB/checkpointer → history API → UI.
6. **Use cases:** Follow-ups, approvals, ticket context, returning users.
7. **Alternatives:** Local storage only, in-memory only, stateless.
8. **Trade-offs:** Continuity vs privacy/storage; multi-device sync; migration.
9. **In NEXUS:** In-memory now; durable checkpointer in M7; React history UI in U1.
10. **Test/evaluate:** Refresh, restart, cross-device, isolation, retention.
11. **Failures:** Lost history, cross-user leakage, stale state, orphaned approvals.
12. **Finding (M3):** Browser reload restores conversation display through the session ID; backend restart still loses state. Durable history and multi-tab isolation are M7.

## H6. Error handling, retry, and accessibility

1. **What:** Clear error states, retry actions, and inclusive design.
2. **Why:** Failures are inevitable; users need recovery and access.
3. **Problem:** Prevents dead ends and excludes users.
4. **Internally:** Typed error codes, user-safe messages, retry with idempotency, focus management, ARIA labels, keyboard support, contrast.
5. **Components/data flow:** Error → UI state → retry action → backend → recovery.
6. **Use cases:** LLM timeout, tool failure, session expiry, network loss.
7. **Alternatives:** Generic errors, auto-retry only, no accessibility work.
8. **Trade-offs:** Simplicity vs diagnosability; retry safety; a11y effort.
9. **In NEXUS:** Friendly error cards with retry; never expose stack traces; WCAG-oriented audit in U3.
10. **Test/evaluate:** Error-state matrix, retry success, keyboard/screen-reader audit.
11. **Failures:** Retry duplicates side effects, focus traps, unreadable contrast.
12. **Finding pending:** U1/U3.

---

# Part I — Study Order and Coverage

## Recommended order

1. A1–A4 (LLM basics, embeddings, prompting, grounding)
2. A5–A13 (agents, planning, reflection, memory, HITL, routing, multi-agent, tools/MCP, reliability)
3. B1 (frameworks)
4. C1–C3 (RAG basics, ingestion, chunking)
5. C4–C8 (vector DB, similarity, hybrid, rerank, query transformation)
6. C9–C18 (advanced retrieval, OKF, CAG, GraphRAG/KAG, agentic RAG, RAG eval)
7. D1–D13 (evaluation and observability)
8. E1–E6 (performance)
9. F1–F9 (backend and deployment)
10. G1–G8 (security and governance)
11. H1–H6 (UI/UX)

## Coverage check

| Area | Cards |
| --- | --- |
| AI/agentic fundamentals | A1–A13 |
| Seven frameworks | B1 |
| RAG/advanced RAG | C1–C18 |
| Agent architecture | A5–A13, B1 |
| Evaluation/observability | D1–D13 |
| Performance | E1–E6 |
| Backend/deployment | F1–F9 |
| Security/governance | G1–G8 |
| UI/UX | H1–H6 |

## Card completion rule

A card moves from “baseline” to “complete” only when it has:

- [ ] a written explanation;
- [ ] an implementation or a deliberate “concept-only” decision;
- [ ] an experiment ID and result;
- [ ] an evaluation metric;
- [ ] a failure/limitation note;
- [ ] an interview question;
- [ ] a link from `PROGRESS.md`.

**Finding pending** is acceptable during roadmap review. It is not acceptable at milestone completion.
