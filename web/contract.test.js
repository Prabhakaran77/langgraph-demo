"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const contract = require("./contract.js");

test("contract version matches the backend public contract", () => {
  assert.equal(contract.CONTRACT_VERSION, "1.4");
});

test("normalizeAssistant drops evaluator internals", () => {
  const assistant = contract.normalizeAssistant({
    id: "assistant-1",
    content: "Restart the VPN client.",
    pending: false,
    verification: "verified",
    score: 95,
    best_score: 95,
    threshold: 80,
    execution_status: "completed",
    issues: ["The grounding check failed."],
    feedback: "Grounded in the knowledge base.",
    evaluations: [
      {
        score: 95,
        passed: true,
        verification_status: "verified",
        threshold: 80,
        issues: [],
        feedback: "Grounded.",
        dimensions: { "RAG grounding": 95 },
        evaluation_reason: "INTERNAL-REASON",
        suggested_correction: "INTERNAL-SUGGESTION",
        failed_criteria: [{ criterion: "grounding", reason: "INTERNAL-REASON" }],
      },
    ],
    messages: ["INTERNAL-MESSAGE"],
    retrieved_context: [{ content: "INTERNAL-CONTENT" }],
    access_fingerprint: "INTERNAL-FINGERPRINT",
  });

  assert.equal(assistant.verificationLabel, "Verified");
  assert.equal(assistant.evaluations[0].dimensions["RAG grounding"], 95);
  assert.equal(
    Object.prototype.hasOwnProperty.call(
      assistant.evaluations[0],
      "evaluation_reason",
    ),
    false,
  );
  assert.equal(
    Object.prototype.hasOwnProperty.call(
      assistant.evaluations[0],
      "failed_criteria",
    ),
    false,
  );
  assert.equal(
    Object.prototype.hasOwnProperty.call(
      assistant.evaluations[0],
      "suggested_correction",
    ),
    false,
  );
  assert.equal(Object.prototype.hasOwnProperty.call(assistant, "messages"), false);
  assert.equal(
    Object.prototype.hasOwnProperty.call(assistant, "retrieved_context"),
    false,
  );
  assert.equal(
    Object.prototype.hasOwnProperty.call(assistant, "access_fingerprint"),
    false,
  );
});

test("normalizeTool denies unknown tools by default", () => {
  const tool = contract.normalizeTool({
    id: "tool-1",
    tool: "mystery_tool",
    label: "Mystery",
    args: { secret: "ARG-SENTINEL" },
    result: "TOOL-OUTPUT-SENTINEL",
    result_kind: "summary",
    success: true,
    citations: [{ document_id: "d", title: "t" }],
  });

  assert.equal(tool.tool, "unsupported");
  assert.equal(tool.result_kind, "denied");
  assert.equal(tool.args, undefined);
  assert.equal(tool.citations.length, 0);
  assert.equal(tool.result, "This action was not executed.");
  assert.equal(tool.blocked, true);
});

test("normalizeTool keeps only public knowledge-base fields", () => {
  const tool = contract.normalizeTool({
    id: "tool-0",
    tool: "search_vpn_knowledge_base",
    label: "Searching Knowledge Base",
    summary: "Searched the knowledge base; 1 authorized source.",
    result: "Searched the knowledge base; 1 authorized source.",
    result_kind: "summary",
    args: { query: "install VPN", tenant_id: "demo", acl_tags: ["secret"] },
    success: true,
    citations: [
      {
        document_id: "doc-1",
        title: "VPN Guide",
        chunk_id: "chk-1",
        snippet: "Open the Company Portal.",
        content: "FULL-CONTEXT-SENTINEL",
      },
    ],
    evidence: [
      {
        document_id: "doc-1",
        chunk_id: "chk-1",
        snippet: "Open the Company Portal.",
        truncated: false,
      },
    ],
    retrieval: {
      backend: "faiss",
      k: 4,
      hit_count: 1,
      zero_hit: false,
      candidate_count: 5,
      denied_count: 4,
      authorization: { access_fingerprint: "FINGERPRINT-SENTINEL" },
    },
    authorization: { access_fingerprint: "FINGERPRINT-SENTINEL" },
  });

  assert.equal(tool.result_kind, "summary");
  assert.deepEqual(tool.args, { query: "install VPN" });
  assert.equal(tool.citations[0].snippet, "Open the Company Portal.");
  assert.equal(tool.citations[0].content, undefined);
  assert.equal(tool.evidence[0].chunk_id, "chk-1");
  assert.equal(tool.retrieval.candidate_count, undefined);
  assert.equal(tool.retrieval.denied_count, undefined);
  assert.equal(tool.authorization, undefined);
});

test("normalizeEvaluation exposes only public fields", () => {
  const evaluation = contract.normalizeEvaluation({
    score: 88,
    passed: false,
    verification_status: "failed",
    threshold: 80,
    issues: ["The grounding check failed."],
    feedback: "Needs more evidence.",
    judge_fallback: false,
    needs_replan: true,
    dimensions: { "RAG grounding": 40 },
    attempt: 1,
    evaluation_reason: "INTERNAL-REASON",
    suggested_correction: "INTERNAL-SUGGESTION",
    failed_criteria: [{ criterion: "grounding", reason: "INTERNAL-REASON" }],
  });

  assert.equal(evaluation.score, 88);
  assert.equal(evaluation.dimensions["RAG grounding"], 40);
  assert.equal(
    Object.prototype.hasOwnProperty.call(evaluation, "evaluation_reason"),
    false,
  );
  assert.equal(
    Object.prototype.hasOwnProperty.call(evaluation, "suggested_correction"),
    false,
  );
  assert.equal(
    Object.prototype.hasOwnProperty.call(evaluation, "failed_criteria"),
    false,
  );
});

test("normalizeTimeline and normalizePlan drop unknown fields and tools", () => {
  const timeline = contract.normalizeTimeline([
    {
      id: "tl-1",
      phase: "tool",
      label: "Mystery",
      status: "success",
      kind: "tool",
      tool: "mystery_tool",
      attempt: 2,
      internal_debug: "TIMELINE-SENTINEL",
    },
  ]);
  assert.equal(timeline[0].tool, "unsupported");
  assert.equal(timeline[0].attempt, 2);
  assert.equal(timeline[0].internal_debug, undefined);

  const plan = contract.normalizePlan({
    goal: "Fix VPN",
    tasks: [
      {
        step: 1,
        description: "Search",
        tool_hint: "mystery_tool",
        internal_note: "PLAN-SENTINEL",
      },
    ],
  });
  assert.equal(plan.tasks[0].tool_hint, null);
  assert.equal(plan.tasks[0].internal_note, undefined);
});

test("mergeCitations deduplicates by chunk id", () => {
  const merged = contract.mergeCitations(
    [{ document_id: "doc-1", title: "VPN Guide", chunk_id: "chk-1", snippet: "first" }],
    [
      { document_id: "doc-1", title: "VPN Guide", chunk_id: "chk-1", snippet: "second" },
      { document_id: "doc-2", title: "VPN FAQ", chunk_id: "chk-2", snippet: "third" },
    ],
  );

  assert.equal(merged.length, 2);
  assert.equal(merged[0].snippet, "first");
  assert.equal(merged[1].chunk_id, "chk-2");
});
