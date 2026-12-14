/*
 * NEXUS public contract helpers.
 *
 * This file is the vanilla client's last line of defence. The backend already
 * projects internal LangGraph/tool/evaluator records through
 * ``support_agent/public_payloads.py``; these helpers re-apply the public
 * allowlist before anything reaches the DOM. Unknown fields are dropped.
 *
 * Loaded as a classic script in the browser and as CommonJS in Node tests.
 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.NexusContract = factory();
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  var CONTRACT_VERSION = "1.4";
  var KNOWN_TOOLS = {
    search_vpn_knowledge_base: true,
    check_vpn_user: true,
    create_support_ticket: true,
    update_ticket: true,
    provision_vpn_user: true,
    unsupported: true,
  };
  var RESULT_KINDS = { summary: true, legacy: true, denied: true };
  var APPROVAL_STATUSES = { pending: true, approved: true, rejected: true };
  var TOOL_ARGS = {
    search_vpn_knowledge_base: ["query"],
    check_vpn_user: ["employee_name"],
    create_support_ticket: ["employee_name", "issue_type"],
    update_ticket: ["ticket_id", "status"],
    provision_vpn_user: ["employee_name"],
    unsupported: [],
  };
  var APPROVAL_ARGS = {
    search_vpn_knowledge_base: ["query"],
    check_vpn_user: ["employee_name"],
    create_support_ticket: ["employee_name", "issue_type", "description"],
    update_ticket: ["ticket_id", "status", "description"],
    provision_vpn_user: ["employee_name"],
    unsupported: [],
  };

  function record(value) {
    return value !== null && typeof value === "object" && !Array.isArray(value)
      ? value
      : {};
  }

  function text(value, fallback) {
    return typeof value === "string" ? value : fallback || "";
  }

  function number(value, fallback) {
    if (typeof value === "number" && Number.isFinite(value)) return value;
    if (typeof value === "string") {
      var parsed = Number(value);
      if (Number.isFinite(parsed)) return parsed;
    }
    return fallback || 0;
  }

  function boolean(value, fallback) {
    return typeof value === "boolean" ? value : Boolean(fallback);
  }

  function strings(value) {
    if (!Array.isArray(value)) return [];
    return value.filter(function (item) {
      return typeof item === "string";
    });
  }

  function safeToolName(value) {
    var name = text(value);
    return KNOWN_TOOLS[name] ? name : "unsupported";
  }

  function labelForVerification(verification) {
    switch (verification) {
      case "verified":
        return "Verified";
      case "failed":
        return "Failed";
      case "unverified":
        return "Unverified";
      default:
        return "In progress";
    }
  }

  function isCitation(value) {
    return Boolean(
      value &&
        typeof value === "object" &&
        (value.chunk_id || value.document_id) &&
        value.title
    );
  }

  function normalizeCitation(value) {
    if (!isCitation(value)) return null;
    return {
      document_id: text(value.document_id),
      title: text(value.title),
      version: text(value.version) || undefined,
      page: number(value.page) || undefined,
      section: text(value.section) || undefined,
      chunk_id: text(value.chunk_id) || undefined,
      snippet: text(value.snippet) || undefined,
      score: typeof value.score === "number" ? value.score : undefined,
    };
  }

  function citations(value) {
    if (!Array.isArray(value)) return [];
    return value
      .map(normalizeCitation)
      .filter(function (citation) {
        return citation !== null;
      });
  }

  function citationKey(citation) {
    if (citation.chunk_id) return "chunk:" + citation.chunk_id;
    return (
      "doc:" +
      citation.document_id +
      "|" +
      (citation.page || "") +
      "|" +
      (citation.section || "")
    );
  }

  function mergeCitations(existing, incoming) {
    var merged = new Map();
    var all = (existing || []).concat(incoming || []);
    for (var index = 0; index < all.length; index += 1) {
      var citation = normalizeCitation(all[index]);
      if (!citation) continue;
      var key = citationKey(citation);
      if (!merged.has(key)) merged.set(key, citation);
    }
    return Array.from(merged.values());
  }

  function normalizeRetrieval(value) {
    var raw = record(value);
    if (!Object.keys(raw).length) return undefined;
    return {
      backend: text(raw.backend) || undefined,
      k: number(raw.k) || undefined,
      latency_ms:
        typeof raw.latency_ms === "number" ? raw.latency_ms : undefined,
      hit_count:
        typeof raw.hit_count === "number" ? raw.hit_count : undefined,
      zero_hit:
        typeof raw.zero_hit === "boolean" ? raw.zero_hit : undefined,
      top_score:
        typeof raw.top_score === "number" ? raw.top_score : null,
    };
  }

  function normalizeEvidence(value) {
    if (!Array.isArray(value)) return [];
    return value
      .map(function (item) {
        var raw = record(item);
        var snippet = text(raw.snippet);
        if (!snippet) return null;
        return {
          chunk_id: text(raw.chunk_id) || undefined,
          document_id: text(raw.document_id) || undefined,
          snippet: snippet,
          truncated:
            typeof raw.truncated === "boolean" ? raw.truncated : undefined,
        };
      })
      .filter(function (item) {
        return item !== null;
      });
  }

  function normalizeArgs(value, toolName, allowedOverride) {
    var raw = record(value);
    var allowed = allowedOverride || TOOL_ARGS[toolName] || [];
    var args = {};
    for (var index = 0; index < allowed.length; index += 1) {
      var key = allowed[index];
      var item = raw[key];
      if (
        typeof item === "string" ||
        typeof item === "number" ||
        typeof item === "boolean"
      ) {
        args[key] = item;
      }
    }
    return Object.keys(args).length ? args : undefined;
  }

  function normalizeApproval(value) {
    var raw = record(value);
    var approvalId = text(raw.approval_id);
    if (!approvalId) return null;
    var tool = text(raw.tool);
    var publicName = KNOWN_TOOLS[tool] ? tool : "unsupported";
    var status = text(raw.status);
    if (!APPROVAL_STATUSES[status]) status = "pending";
    return {
      approval_id: approvalId,
      call_id: text(raw.call_id) || undefined,
      tool: publicName,
      label:
        text(raw.label) ||
        (publicName === "unsupported" ? "Sensitive action" : publicName),
      args:
        publicName === "unsupported"
          ? undefined
          : normalizeArgs(raw.args, publicName, APPROVAL_ARGS[publicName]),
      status: status,
      warning: text(raw.warning) || undefined,
    };
  }

  function normalizeApprovals(value) {
    if (!Array.isArray(value)) return [];
    return value
      .slice(0, 10)
      .map(normalizeApproval)
      .filter(function (item) {
        return item !== null;
      });
  }

  function normalizeApprovalRequest(value) {
    var raw = record(value);
    var approvals = normalizeApprovals(raw.approvals);
    if (!approvals.length) return null;
    return {
      type: "approval_required",
      turn_id: text(raw.turn_id) || undefined,
      session_id: text(raw.session_id) || undefined,
      approvals: approvals,
      user: text(raw.user) || undefined,
    };
  }

  function normalizePlan(value) {
    if (!value || typeof value !== "object") return null;
    var raw = record(value);
    return {
      goal: text(raw.goal) || undefined,
      tasks: Array.isArray(raw.tasks)
        ? raw.tasks.slice(0, 20).map(function (task) {
            var item = record(task);
            return {
              step: number(item.step) || undefined,
              description: text(item.description),
              tool_hint: KNOWN_TOOLS[text(item.tool_hint)]
                ? text(item.tool_hint)
                : null,
            };
          })
        : [],
      summary: text(raw.summary) || undefined,
      requires_tools:
        typeof raw.requires_tools === "boolean"
          ? raw.requires_tools
          : undefined,
      status: text(raw.status) || undefined,
    };
  }

  function normalizeTimeline(value) {
    if (!Array.isArray(value)) return [];
    return value
      .filter(function (item) {
        return item && typeof item === "object";
      })
      .slice(0, 100)
      .map(function (item, index) {
        var entry = record(item);
        var tool = text(entry.tool);
        return {
          id: text(entry.id) || "timeline-" + index,
          phase: text(entry.phase) || "status",
          label: text(entry.label) || "Working",
          detail: text(entry.detail),
          status: text(entry.status) || "running",
          kind: text(entry.kind) || "status",
          tool: tool ? safeToolName(tool) : undefined,
          attempt:
            typeof entry.attempt === "number" ? entry.attempt : undefined,
        };
      });
  }

  function normalizeTool(value) {
    var raw = record(value);
    var name = text(raw.tool);
    if (!name) return null;
    var publicName = safeToolName(name);
    var denied = publicName === "unsupported";
    var kind = text(raw.result_kind);
    if (denied) {
      kind = "denied";
    } else if (!RESULT_KINDS[kind]) {
      kind = "summary";
    }
    return {
      id: text(raw.id) || "tool-" + publicName,
      tool: publicName,
      label: denied ? "Unsupported action" : text(raw.label) || publicName,
      summary: denied
        ? "This action is not available."
        : text(raw.summary) || undefined,
      args: normalizeArgs(raw.args, publicName),
      result: denied
        ? "This action was not executed."
        : text(raw.result) || undefined,
      result_kind: kind,
      success: denied
        ? false
        : typeof raw.success === "boolean"
          ? raw.success
          : undefined,
      blocked: denied
        ? true
        : typeof raw.blocked === "boolean"
          ? raw.blocked
          : undefined,
      duplicate: denied
        ? false
        : typeof raw.duplicate === "boolean"
          ? raw.duplicate
          : undefined,
      timestamp: text(raw.timestamp) || undefined,
      citations: denied ? [] : citations(raw.citations),
      evidence: denied ? [] : normalizeEvidence(raw.evidence),
      retrieval: denied ? undefined : normalizeRetrieval(raw.retrieval),
    };
  }

  function normalizeEvaluation(value) {
    var raw = record(value);
    var dimensions = {};
    var sourceDimensions = record(raw.dimensions);
    Object.keys(sourceDimensions).forEach(function (key) {
      if (typeof sourceDimensions[key] === "number") {
        dimensions[key] = sourceDimensions[key];
      }
    });
    return {
      score: number(raw.score),
      passed: boolean(raw.passed),
      verification_status: text(raw.verification_status) || "unavailable",
      threshold: number(raw.threshold, 80),
      issues: strings(raw.issues).slice(0, 10),
      feedback: text(raw.feedback),
      judge_fallback: boolean(raw.judge_fallback),
      needs_replan: boolean(raw.needs_replan),
      dimensions: dimensions,
      attempt: number(raw.attempt),
    };
  }

  function normalizeCorrection(value) {
    var raw = record(value);
    return {
      attempt: number(raw.attempt),
      max_attempts: number(raw.max_attempts, 2),
      target: raw.target === "planner" ? "planner" : "executor",
      issues: strings(raw.issues).slice(0, 10),
      reason: text(raw.reason),
    };
  }

  function normalizeAssistant(value) {
    if (!value || typeof value !== "object") return null;
    var raw = record(value);
    var verification = text(raw.verification) || "pending";
    var evaluations = Array.isArray(raw.evaluations)
      ? raw.evaluations.map(normalizeEvaluation)
      : [];
    var evaluation =
      raw.evaluation && typeof raw.evaluation === "object"
        ? normalizeEvaluation(raw.evaluation)
        : undefined;
    var tools = Array.isArray(raw.tools)
      ? raw.tools
          .map(normalizeTool)
          .filter(function (tool) {
            return tool !== null;
          })
      : [];
    return {
      id: text(raw.id),
      role: "assistant",
      requestId: text(raw.request_id) || undefined,
      turnId: text(raw.turn_id) || undefined,
      content: text(raw.content),
      pending: boolean(raw.pending),
      verification: verification,
      verificationLabel:
        text(raw.verification_label) || labelForVerification(verification),
      score: number(raw.score),
      bestScore: number(raw.best_score, number(raw.score)),
      threshold: number(raw.threshold, 80),
      executionStatus: text(raw.execution_status),
      issues: strings(raw.issues).slice(0, 10),
      feedback: text(raw.feedback),
      timeline: normalizeTimeline(raw.timeline),
      tools: tools,
      plan: normalizePlan(raw.plan),
      evaluations: evaluations,
      evaluation: evaluation,
      corrections: Array.isArray(raw.corrections)
        ? raw.corrections.map(normalizeCorrection)
        : [],
      correctionAttempts: number(raw.correction_attempts),
      demoMode: boolean(raw.demo_mode),
      createdAt: text(raw.created_at),
      completedAt: text(raw.completed_at) || null,
      currentStatus: text(raw.current_status) || "",
      citations: citations(raw.citations),
      approvals: normalizeApprovals(raw.approvals),
    };
  }

  return {
    CONTRACT_VERSION: CONTRACT_VERSION,
    normalizeArgs: normalizeArgs,
    normalizeApproval: normalizeApproval,
    normalizeApprovals: normalizeApprovals,
    normalizeApprovalRequest: normalizeApprovalRequest,
    normalizeAssistant: normalizeAssistant,
    normalizeCorrection: normalizeCorrection,
    normalizeEvaluation: normalizeEvaluation,
    normalizeEvidence: normalizeEvidence,
    normalizePlan: normalizePlan,
    normalizeRetrieval: normalizeRetrieval,
    normalizeTimeline: normalizeTimeline,
    normalizeTool: normalizeTool,
    isCitation: isCitation,
    citationKey: citationKey,
    mergeCitations: mergeCitations,
    labelForVerification: labelForVerification,
  };
});
