(() => {
  "use strict";

  const STORAGE_SESSION = "vpn-support-session";
  const STORAGE_DEMO = "vpn-support-demo";

  const BOT_ICON = `
    <svg viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <rect x="5" y="7.5" width="14" height="11" rx="3.4" stroke="currentColor" stroke-width="1.5" />
      <path d="M12 4.2v3.3M8.7 12h.01M15.3 12h.01M9.2 15.2c.8.7 1.7 1 2.8 1s2-.3 2.8-1" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" />
      <path d="M3.5 12.2v2.2M20.5 12.2v2.2" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" />
    </svg>`;

  const storage = {
    get(key) {
      try {
        return window.localStorage.getItem(key);
      } catch (_) {
        return null;
      }
    },
    set(key, value) {
      try {
        window.localStorage.setItem(key, value);
      } catch (_) {
        /* localStorage can be unavailable in private browsing. */
      }
    },
    remove(key) {
      try {
        window.localStorage.removeItem(key);
      } catch (_) {
        /* ignore */
      }
    },
  };

  const dom = {
    body: document.body,
    sidebar: document.querySelector(".sidebar"),
    backdrop: document.getElementById("sidebar-backdrop"),
    menuButton: document.getElementById("menu-button"),
    newChat: document.getElementById("new-chat"),
    newChatHeader: document.getElementById("new-chat-header"),
    demoToggle: document.getElementById("demo-toggle"),
    demoHint: document.getElementById("demo-hint"),
    chatScroll: document.getElementById("chat-scroll"),
    welcome: document.getElementById("welcome"),
    messages: document.getElementById("messages"),
    composer: document.getElementById("composer"),
    input: document.getElementById("message-input"),
    send: document.getElementById("send-button"),
    composerStatus: document.getElementById("composer-status"),
    composerStatusText: document.getElementById("composer-status-text"),
    connectionDot: document.getElementById("connection-dot"),
    connectionLabel: document.getElementById("connection-label"),
    modelInfo: document.getElementById("model-info"),
    toastContainer: document.getElementById("toast-container"),
  };

  const state = {
    sessionId: storage.get(STORAGE_SESSION),
    demoMode: storage.get(STORAGE_DEMO) === "true",
    messages: [],
    streaming: false,
    maxCorrectionAttempts: 2,
    model: "Gemini",
  };

  // ---------------------------------------------------------------------
  // Small helpers
  // ---------------------------------------------------------------------

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function safeClass(value) {
    return String(value || "")
      .toLowerCase()
      .replace(/[^a-z0-9_-]/g, "");
  }

  function nowId(prefix) {
    return `${prefix}-${Date.now()}-${Math.random().toString(16).slice(2, 8)}`;
  }

  function escapeHtml(value) {
    return String(value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function renderInlineMarkdown(text) {
    let output = escapeHtml(text);
    output = output.replace(/`([^`]+)`/g, "<code>$1</code>");
    output = output.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    output = output.replace(/(^|[^*])\*([^*\n]+)\*(?!\*)/g, "$1<em>$2</em>");
    output = output.replace(
      /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,
      '<a href="$2" target="_blank" rel="noreferrer noopener">$1</a>'
    );
    return output;
  }

  function appendMarkdownBlocks(container, text) {
    const lines = String(text || "").replace(/\r\n?/g, "\n").split("\n");
    let index = 0;

    const isBlockStart = (line) =>
      /^\s*([-*+]\s+|\d+[.)]\s+|#{1,3}\s+|>\s?|```)/.test(line);

    while (index < lines.length) {
      const line = lines[index];
      if (!line.trim()) {
        index += 1;
        continue;
      }

      const heading = line.match(/^(#{1,3})\s+(.*)$/);
      if (heading) {
        const node = document.createElement(
          heading[1].length === 1 ? "h3" : "h4"
        );
        node.innerHTML = renderInlineMarkdown(heading[2]);
        container.appendChild(node);
        index += 1;
        continue;
      }

      if (/^\s*[-*+]\s+/.test(line)) {
        const list = document.createElement("ul");
        while (index < lines.length && /^\s*[-*+]\s+/.test(lines[index])) {
          const item = document.createElement("li");
          item.innerHTML = renderInlineMarkdown(
            lines[index].replace(/^\s*[-*+]\s+/, "")
          );
          list.appendChild(item);
          index += 1;
        }
        container.appendChild(list);
        continue;
      }

      if (/^\s*\d+[.)]\s+/.test(line)) {
        const list = document.createElement("ol");
        while (index < lines.length && /^\s*\d+[.)]\s+/.test(lines[index])) {
          const item = document.createElement("li");
          item.innerHTML = renderInlineMarkdown(
            lines[index].replace(/^\s*\d+[.)]\s+/, "")
          );
          list.appendChild(item);
          index += 1;
        }
        container.appendChild(list);
        continue;
      }

      if (/^\s*>\s?/.test(line)) {
        const quote = document.createElement("blockquote");
        const parts = [];
        while (index < lines.length && /^\s*>\s?/.test(lines[index])) {
          parts.push(lines[index].replace(/^\s*>\s?/, ""));
          index += 1;
        }
        quote.innerHTML = renderInlineMarkdown(parts.join(" "));
        container.appendChild(quote);
        continue;
      }

      const parts = [];
      while (
        index < lines.length &&
        lines[index].trim() &&
        !isBlockStart(lines[index])
      ) {
        parts.push(lines[index].trim());
        index += 1;
      }
      const paragraph = document.createElement("p");
      paragraph.innerHTML = renderInlineMarkdown(parts.join(" "));
      container.appendChild(paragraph);
    }
  }

  function renderMarkdown(text) {
    const source = String(text || "").replace(/\r\n?/g, "\n");
    const fragment = document.createDocumentFragment();
    const fence = /```([^\n`]*)\n?([\s\S]*?)```/g;
    let lastIndex = 0;
    let match;

    while ((match = fence.exec(source))) {
      appendMarkdownBlocks(fragment, source.slice(lastIndex, match.index));
      const pre = document.createElement("pre");
      pre.className = "markdown-code";
      const code = document.createElement("code");
      code.textContent = match[2].replace(/\n$/, "");
      pre.appendChild(code);
      fragment.appendChild(pre);
      lastIndex = fence.lastIndex;
    }
    appendMarkdownBlocks(fragment, source.slice(lastIndex));
    return fragment;
  }

  function normalizeAssistant(raw) {
    if (!raw) return null;
    const assistant = {
      ...raw,
      role: "assistant",
      pending: Boolean(raw.pending),
      verification: raw.verification || "pending",
      verificationLabel:
        raw.verification_label || labelForVerification(raw.verification),
      bestScore: raw.best_score ?? null,
      correctionAttempts: raw.correction_attempts ?? 0,
      demoMode: Boolean(raw.demo_mode),
      executionStatus: raw.execution_status || "",
      currentStatus: raw.current_status || "",
      timeline: Array.isArray(raw.timeline) ? raw.timeline : [],
      tools: Array.isArray(raw.tools) ? raw.tools : [],
      citations: Array.isArray(raw.citations)
        ? raw.citations.filter(isCitation)
        : [],
      evaluations: Array.isArray(raw.evaluations) ? raw.evaluations : [],
      corrections: Array.isArray(raw.corrections) ? raw.corrections : [],
      issues: Array.isArray(raw.issues) ? raw.issues : [],
      plan: raw.plan || null,
    };
    if (!assistant.id) {
      assistant.id = nowId("assistant");
    }
    return assistant;
  }

  function isCitation(value) {
    return Boolean(
      value &&
        typeof value === "object" &&
        (value.chunk_id || value.document_id) &&
        value.title
    );
  }

  function citationKey(citation) {
    if (citation.chunk_id) return `chunk:${citation.chunk_id}`;
    return `doc:${citation.document_id}|${citation.page || ""}|${
      citation.section || ""
    }`;
  }

  function mergeCitations(existing, incoming) {
    const merged = new Map();
    for (const citation of [...(existing || []), ...(incoming || [])]) {
      if (!isCitation(citation)) continue;
      const key = citationKey(citation);
      if (!merged.has(key)) merged.set(key, citation);
    }
    return [...merged.values()];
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

  function failRunningTimeline(message) {
    if (!Array.isArray(message.timeline)) return;
    message.timeline = message.timeline.map((entry) =>
      entry && entry.status === "running" ? { ...entry, status: "failed" } : entry
    );
  }

  function createPendingAssistant() {
    return {
      id: nowId("pending"),
      role: "assistant",
      content: "",
      pending: true,
      verification: "pending",
      verificationLabel: "In progress",
      score: null,
      bestScore: null,
      threshold: 80,
      executionStatus: "",
      issues: [],
      feedback: "",
      timeline: [],
      tools: [],
      citations: [],
      plan: null,
      evaluations: [],
      corrections: [],
      correctionAttempts: 0,
      demoMode: state.demoMode,
      currentStatus: "Planning…",
      createdAt: new Date().toISOString(),
      completedAt: null,
    };
  }

  function upsertById(list, item) {
    if (!item || !item.id) {
      list.push(item);
      return;
    }
    const existing = list.findIndex((entry) => entry.id === item.id);
    if (existing >= 0) {
      list[existing] = item;
    } else {
      list.push(item);
    }
  }

  // ---------------------------------------------------------------------
  // Rendering
  // ---------------------------------------------------------------------

  function isNearBottom() {
    const node = dom.chatScroll;
    return node.scrollHeight - node.scrollTop - node.clientHeight < 170;
  }

  function scrollToBottom(force = false) {
    if (!force && !isNearBottom()) return;
    window.requestAnimationFrame(() => {
      dom.chatScroll.scrollTop = dom.chatScroll.scrollHeight;
    });
  }

  function renderAll({ scroll = false } = {}) {
    const openKeys = new Set(
      Array.from(dom.messages.querySelectorAll("details[open][data-key]")).map(
        (node) => node.dataset.key
      )
    );
    const shouldStick = scroll || isNearBottom();

    dom.messages.replaceChildren();
    dom.welcome.hidden = state.messages.length > 0;

    for (const message of state.messages) {
      const node =
        message.role === "user"
          ? renderUserMessage(message)
          : renderAssistantMessage(message);
      dom.messages.appendChild(node);
    }

    if (openKeys.size) {
      dom.messages.querySelectorAll("details[data-key]").forEach((node) => {
        if (openKeys.has(node.dataset.key)) {
          node.open = true;
        }
      });
    }

    if (shouldStick) {
      scrollToBottom(true);
    }
  }

  function renderUserMessage(message) {
    const row = el("div", "message-row user");
    row.appendChild(el("div", "user-bubble", message.content));
    return row;
  }

  function renderAssistantMessage(message) {
    const row = el("div", "message-row assistant");

    const avatar = el("div", "assistant-avatar");
    avatar.innerHTML = BOT_ICON;
    avatar.setAttribute("aria-hidden", "true");

    const card = el("div", "assistant-card");

    const header = el("div", "assistant-header");
    header.appendChild(el("span", "assistant-name", "VPN Support Agent"));
    header.appendChild(
      el(
        "span",
        `assistant-tag${message.demoMode ? " demo" : ""}`,
        message.demoMode ? "Self-correction demo" : "Tool-backed"
      )
    );
    if (message.correctionAttempts > 0) {
      header.appendChild(
        el(
          "span",
          "assistant-tag retry",
          `Retried ${message.correctionAttempts}×`
        )
      );
    }
    card.appendChild(header);

    if (message.pending) {
      const typing = el("div", "typing-row");
      const dots = el("span", "typing-dots");
      dots.innerHTML = "<span></span><span></span><span></span>";
      typing.appendChild(dots);
      typing.appendChild(
        el("span", "typing-text", message.currentStatus || "Working…")
      );
      card.appendChild(typing);
    }

    if (message.timeline && message.timeline.length) {
      card.appendChild(renderTimeline(message));
    }

    if (message.plan) {
      card.appendChild(renderPlan(message));
    }

    if (message.tools && message.tools.length) {
      card.appendChild(renderTools(message));
    }

    if (!message.pending && message.content) {
      const content = el("div", "assistant-content");
      content.appendChild(renderMarkdown(message.content));
      card.appendChild(content);
    }

    if (!message.pending && message.citations && message.citations.length) {
      card.appendChild(renderSources(message.citations));
    }

    if (!message.pending) {
      card.appendChild(renderVerification(message));
    }

    row.appendChild(avatar);
    row.appendChild(card);
    return row;
  }

  function renderSources(citations) {
    const details = el("details", "sources");
    const count = citations.length;
    const summary = el("summary", "sources-summary");
    summary.appendChild(el("span", "sources-icon", "❝"));
    summary.appendChild(
      el("span", "sources-title", `Sources (${count})`)
    );
    summary.appendChild(
      el("span", "sources-meta", "Cited from the VPN knowledge base")
    );
    details.appendChild(summary);

    const list = el("ol", "source-list");
    citations.forEach((citation, index) => {
      const item = el("li", "source-item");
      const head = el("div", "source-head");
      head.appendChild(el("span", "source-index", `S${index + 1}`));
      head.appendChild(el("span", "source-title", citation.title));
      item.appendChild(head);

      const location = [citation.section, citation.page ? `p. ${citation.page}` : ""]
        .filter(Boolean)
        .join(" · ");
      if (location) {
        item.appendChild(el("div", "source-location", location));
      }
      if (citation.snippet) {
        item.appendChild(el("p", "source-snippet", citation.snippet));
      }
      if (citation.version) {
        item.appendChild(el("div", "source-version", `Version ${citation.version}`));
      }
      list.appendChild(item);
    });
    details.appendChild(list);
    return details;
  }

  function renderTimeline(message) {
    const timeline = el("div", "timeline");
    timeline.setAttribute("aria-label", "Agent workflow");

    for (const entry of message.timeline) {
      const status = safeClass(entry.status || "running");
      const kind = safeClass(entry.kind || "status");
      const item = el("div", `timeline-item status-${status} kind-${kind}`);

      const icon = el("span", "timeline-icon");
      if (status === "running") {
        icon.innerHTML = '<span class="spinner"></span>';
      } else {
        icon.textContent = timelineGlyph(status, kind);
      }
      icon.setAttribute("aria-hidden", "true");

      const body = el("div", "timeline-body");
      body.appendChild(el("div", "timeline-label", entry.label || "Working"));
      if (entry.detail) {
        body.appendChild(el("div", "timeline-detail", entry.detail));
      }

      item.appendChild(icon);
      item.appendChild(body);
      timeline.appendChild(item);
    }

    return timeline;
  }

  function timelineGlyph(status, kind) {
    if (kind === "correction") return "↻";
    switch (status) {
      case "success":
      case "passed":
      case "verified":
        return "✓";
      case "failed":
        return "✕";
      case "blocked":
      case "unverified":
        return "!";
      default:
        return "•";
    }
  }

  function renderPlan(message) {
    const plan = message.plan;
    const tasks = Array.isArray(plan.tasks) ? plan.tasks : [];
    const details = el("details", "activity");
    details.dataset.key = `plan-${message.id}`;

    const summary = el("summary", "activity-summary");
    summary.appendChild(el("span", "activity-icon", "▤"));
    summary.appendChild(el("span", "activity-title", "Plan"));
    summary.appendChild(
      el(
        "span",
        "activity-meta",
        `${tasks.length} step${tasks.length === 1 ? "" : "s"}`
      )
    );
    details.appendChild(summary);

    const body = el("div", "activity-body");
    if (plan.goal) {
      body.appendChild(el("p", "plan-goal", plan.goal));
    }

    if (tasks.length) {
      const list = el("ol", "plan-list");
      for (const task of tasks) {
        const item = el("li", "plan-task");
        item.appendChild(
          el("span", "plan-task-desc", task.description || "Task")
        );
        if (task.tool_hint) {
          item.appendChild(el("code", "tool-chip", task.tool_hint));
        }
        list.appendChild(item);
      }
      body.appendChild(list);
    } else {
      body.appendChild(el("p", "plan-goal", "No plan tasks were returned."));
    }

    if (plan.status === "fallback") {
      body.appendChild(
        el(
          "p",
          "plan-note",
          "The planner used its safe fallback plan for this turn."
        )
      );
    }

    details.appendChild(body);
    return details;
  }

  function renderTools(message) {
    const details = el("details", "activity");
    details.dataset.key = `tools-${message.id}`;

    const summary = el("summary", "activity-summary");
    summary.appendChild(el("span", "activity-icon", "⌘"));
    summary.appendChild(el("span", "activity-title", "Tool activity"));
    summary.appendChild(
      el(
        "span",
        "activity-meta",
        `${message.tools.length} call${message.tools.length === 1 ? "" : "s"}`
      )
    );
    details.appendChild(summary);

    const body = el("div", "activity-body tool-list");
    for (const tool of message.tools) {
      body.appendChild(renderToolItem(message, tool));
    }
    details.appendChild(body);
    return details;
  }

  function renderToolItem(message, tool) {
    const status = toolStatus(tool);
    const item = el("details", "tool-item");
    item.dataset.key = `tool-${message.id}-${tool.id || tool.tool}`;

    const summary = el("summary", "tool-summary");
    summary.appendChild(el("span", `tool-dot ${status}`));
    summary.appendChild(el("span", "tool-name", tool.tool || "tool"));
    if (tool.label) {
      summary.appendChild(el("span", "tool-label", tool.label));
    }
    summary.appendChild(el("span", `tool-status ${status}`, toolStatusLabel(tool)));
    item.appendChild(summary);

    const body = el("div", "tool-body");
    if (tool.retrieval && tool.retrieval.backend) {
      const hits = Number(tool.retrieval.hit_count) || 0;
      const backend =
        tool.retrieval.backend === "faiss-fallback"
          ? "FAISS fallback"
          : tool.retrieval.backend;
      body.appendChild(
        el(
          "p",
          "tool-note",
          `Retrieved ${hits} source${hits === 1 ? "" : "s"} via ${backend}${
            tool.retrieval.zero_hit ? " (no evidence found)" : ""
          }.`
        )
      );
    }
    body.appendChild(
      renderPreBlock("Arguments", JSON.stringify(tool.args || {}, null, 2))
    );
    body.appendChild(renderPreBlock("Result", tool.result || "(empty result)"));

    if (tool.duplicate) {
      body.appendChild(
        el(
          "p",
          "tool-note",
          "Cached result reused to avoid repeating a side effect."
        )
      );
    } else if (tool.blocked) {
      body.appendChild(
        el("p", "tool-note", "Blocked by a business or consent rule.")
      );
    } else if (!tool.success) {
      body.appendChild(el("p", "tool-note", "The tool returned an error."));
    }

    item.appendChild(body);
    return item;
  }

  function toolStatus(tool) {
    if (tool.duplicate) return "success";
    if (tool.blocked) return "blocked";
    if (tool.success) return "success";
    return "failed";
  }

  function toolStatusLabel(tool) {
    if (tool.duplicate) return "Cached";
    if (tool.blocked) return "Blocked";
    if (tool.success) return "Success";
    return "Error";
  }

  function renderPreBlock(label, text) {
    const block = el("div", "code-block");
    block.appendChild(el("div", "code-head", label));
    const pre = el("pre");
    pre.appendChild(el("code", null, text));
    block.appendChild(pre);
    return block;
  }

  function renderVerification(message) {
    const verification = message.verification || "unverified";
    const footer = el("div", `verification ${safeClass(verification)}`);

    footer.appendChild(
      el("span", "verification-icon", verificationGlyph(verification))
    );
    footer.appendChild(
      el(
        "span",
        "verification-label",
        message.verificationLabel || labelForVerification(verification)
      )
    );

    const meta = el("span", "verification-meta");
    if (verification === "verified") {
      meta.textContent = `${message.score ?? 0}/${message.threshold ?? 80}`;
    } else if (verification === "failed") {
      if (
        Number.isFinite(Number(message.bestScore)) &&
        Number(message.bestScore) >= 0 &&
        Number(message.bestScore) !== Number(message.score)
      ) {
        meta.textContent = `Best ${message.bestScore}/${message.threshold ?? 80}`;
      } else if (Number.isFinite(Number(message.score))) {
        meta.textContent = `${message.score}/${message.threshold ?? 80}`;
      } else {
        meta.textContent = "Escalated";
      }
    } else {
      meta.textContent = "LLM judge unavailable";
    }

    if (message.correctionAttempts > 0) {
      meta.textContent += ` · ${message.correctionAttempts} correction${
        message.correctionAttempts === 1 ? "" : "s"
      }`;
    }
    footer.appendChild(meta);

    const evaluations = Array.isArray(message.evaluations)
      ? message.evaluations
      : [];
    const lastEvaluation =
      message.evaluation ||
      (evaluations.length ? evaluations[evaluations.length - 1] : null);
    const issues =
      Array.isArray(message.issues) && message.issues.length
        ? message.issues
        : lastEvaluation?.issues || [];
    const dimensions = lastEvaluation?.dimensions || {};
    const hasDimensions = Object.values(dimensions).some(
      (value) => Number(value) > 0
    );
    const feedback = message.feedback || lastEvaluation?.feedback || "";

    if (issues.length || hasDimensions || feedback) {
      const details = el("details", "verification-details");
      details.dataset.key = `issues-${message.id}`;
      details.open = verification !== "verified";

      const summary = el(
        "summary",
        null,
        verification === "verified"
          ? "Evaluation details"
          : "Why this result?"
      );
      details.appendChild(summary);

      const body = el("div", "verification-body");

      if (issues.length) {
        const list = el("ul", "issue-list");
        for (const issue of issues) {
          list.appendChild(el("li", null, String(issue)));
        }
        body.appendChild(list);
      }

      if (feedback) {
        body.appendChild(el("p", "evaluation-feedback", feedback));
      }

      if (lastEvaluation?.judge_fallback) {
        body.appendChild(
          el(
            "p",
            "evaluation-feedback",
            "The LLM judge was unavailable, so the answer is marked unverified instead of passed."
          )
        );
      }

      if (hasDimensions) {
        const grid = el("div", "dimension-grid");
        for (const [name, value] of Object.entries(dimensions)) {
          const score = Math.max(0, Math.min(100, Number(value) || 0));
          const row = el("div", "dimension");
          row.appendChild(el("span", "dimension-label", name));
          const bar = el("span", "dimension-bar");
          const fill = el("span", "dimension-fill");
          fill.style.width = `${score}%`;
          bar.appendChild(fill);
          row.appendChild(bar);
          row.appendChild(el("span", "dimension-score", String(score)));
          grid.appendChild(row);
        }
        body.appendChild(grid);
      }

      details.appendChild(body);
      footer.appendChild(details);
    }

    return footer;
  }

  function verificationGlyph(verification) {
    switch (verification) {
      case "verified":
        return "✓";
      case "failed":
        return "✕";
      case "unverified":
        return "!";
      default:
        return "•";
    }
  }

  // ---------------------------------------------------------------------
  // Composer and connection state
  // ---------------------------------------------------------------------

  function setComposerStatus(text) {
    if (!text) {
      dom.composerStatus.hidden = true;
      dom.composerStatusText.textContent = "";
      return;
    }
    dom.composerStatus.hidden = false;
    dom.composerStatusText.textContent = text;
  }

  function setComposerBusy(busy, status = "") {
    state.streaming = busy;
    dom.send.disabled = busy;
    dom.composer.classList.toggle("is-busy", busy);
    dom.composer.setAttribute("aria-busy", busy ? "true" : "false");
    setComposerStatus(busy ? status || "Working…" : "");
  }

  function autoResize() {
    dom.input.style.height = "auto";
    const next = Math.min(dom.input.scrollHeight, 180);
    dom.input.style.height = `${next}px`;
  }

  function setConnection(status) {
    dom.connectionDot.className = `connection-dot ${status}`;
    if (status === "online") {
      dom.connectionLabel.textContent = "Connected";
    } else if (status === "offline") {
      dom.connectionLabel.textContent = "Offline";
    } else {
      dom.connectionLabel.textContent = "Connecting…";
    }
  }

  function showToast(message) {
    if (!message) return;
    while (dom.toastContainer.children.length >= 3) {
      dom.toastContainer.firstElementChild.remove();
    }
    const toast = el("div", "toast", message);
    dom.toastContainer.appendChild(toast);
    window.requestAnimationFrame(() => toast.classList.add("visible"));
    window.setTimeout(() => {
      toast.classList.remove("visible");
      window.setTimeout(() => toast.remove(), 250);
    }, 4200);
  }

  function syncDemoUI() {
    dom.demoToggle.checked = state.demoMode;
    dom.body.classList.toggle("demo-on", state.demoMode);
    dom.demoHint.textContent = state.demoMode
      ? "Turns intentionally fail one evaluation, then the agent retries and shows the corrected answer."
      : "Enable to make each turn intentionally fail one evaluation, then watch the agent correct itself.";
  }

  function openSidebar() {
    dom.body.classList.add("sidebar-open");
    dom.menuButton.setAttribute("aria-expanded", "true");
  }

  function closeSidebar() {
    dom.body.classList.remove("sidebar-open");
    dom.menuButton.setAttribute("aria-expanded", "false");
  }

  function fillPrompt(prompt) {
    if (state.streaming) return;
    dom.input.value = prompt;
    autoResize();
    dom.input.focus();
    dom.input.setSelectionRange(dom.input.value.length, dom.input.value.length);
    closeSidebar();
  }

  // ---------------------------------------------------------------------
  // API and streaming
  // ---------------------------------------------------------------------

  async function api(path, options = {}) {
    const response = await fetch(path, {
      headers: {
        "Content-Type": "application/json",
        ...(options.headers || {}),
      },
      ...options,
    });
    if (!response.ok) {
      let detail = `Request failed (${response.status})`;
      try {
        const data = await response.json();
        if (data && data.detail) detail = String(data.detail);
      } catch (_) {
        /* ignore non-JSON errors */
      }
      throw new Error(detail);
    }
    return response.json();
  }

  async function initSession({ restoreHistory = true } = {}) {
    setConnection("connecting");
    const payload = { session_id: state.sessionId };
    const storedDemo = storage.get(STORAGE_DEMO);
    if (storedDemo !== null) {
      payload.demo_mode = storedDemo === "true";
    }
    const data = await api("/api/session", {
      method: "POST",
      body: JSON.stringify(payload),
    });

    state.sessionId = data.session_id;
    state.demoMode = Boolean(data.demo_mode);
    state.maxCorrectionAttempts = Number(data.max_correction_attempts) || 2;
    state.model = data.model || "Gemini";
    storage.set(STORAGE_SESSION, state.sessionId);
    storage.set(STORAGE_DEMO, String(state.demoMode));

    dom.modelInfo.textContent = `${state.model} · ${state.maxCorrectionAttempts} max corrections`;
    syncDemoUI();

    if (restoreHistory) {
      state.messages = [];
      const history = Array.isArray(data.history) ? data.history : [];
      history.forEach((turn, index) => {
        const turnId = turn.id || index;
        state.messages.push({
          id: `user-${turnId}`,
          role: "user",
          content: turn.user,
        });
        const assistant = normalizeAssistant(turn.assistant);
        if (assistant) state.messages.push(assistant);
      });
    }

    renderAll({ scroll: true });
    setConnection("online");
  }

  async function sendMessage(rawText) {
    const message = String(rawText || "").trim();
    if (!message || state.streaming) return;

    if (!state.sessionId) {
      try {
        await initSession();
      } catch (error) {
        setConnection("offline");
        showToast(error.message || "Could not reach the agent server.");
        return;
      }
    }

    closeSidebar();

    const userMessage = {
      id: nowId("user"),
      role: "user",
      content: message,
    };
    const assistant = createPendingAssistant();

    state.messages.push(userMessage, assistant);
    dom.input.value = "";
    autoResize();
    setComposerBusy(true, "Planning…");
    renderAll({ scroll: true });

    try {
      await streamChat(message, assistant);
    } catch (error) {
      assistant.pending = false;
      assistant.verification = "failed";
      assistant.verificationLabel = "Failed";
      assistant.executionStatus = "error";
      assistant.currentStatus = "";
      assistant.content =
        error.message || "Something went wrong while contacting the agent.";
      assistant.issues = [assistant.content];
      failRunningTimeline(assistant);
      renderAll({ scroll: true });
      showToast(assistant.content);
      setConnection("offline");
    } finally {
      setComposerBusy(false);
      dom.input.focus();
    }
  }

  async function streamChat(message, assistant) {
    const response = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        session_id: state.sessionId,
        message,
        demo_mode: state.demoMode,
      }),
    });

    if (!response.ok) {
      let detail = `Request failed (${response.status})`;
      try {
        const data = await response.json();
        if (data && data.detail) detail = String(data.detail);
      } catch (_) {
        /* ignore */
      }
      throw new Error(detail);
    }

    if (!response.body) {
      throw new Error("This browser does not support streaming responses.");
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let finalReceived = false;

    const applyEvent = (event, payload) => {
      switch (event) {
        case "assistant_start": {
          if (payload.assistant && payload.assistant.id) {
            assistant.id = payload.assistant.id;
          }
          break;
        }
        case "status": {
          if (Array.isArray(payload.timeline)) {
            assistant.timeline = payload.timeline;
          }
          if (payload.current_status) {
            assistant.currentStatus = payload.current_status;
          }
          setComposerStatus(assistant.currentStatus);
          renderAll();
          break;
        }
        case "plan": {
          assistant.plan = payload.plan || null;
          if (Array.isArray(payload.timeline)) {
            assistant.timeline = payload.timeline;
          }
          if (payload.current_status) {
            assistant.currentStatus = payload.current_status;
          }
          setComposerStatus(assistant.currentStatus);
          renderAll();
          break;
        }
        case "tool": {
          if (payload.tool) {
            upsertById(assistant.tools, payload.tool);
            assistant.citations = mergeCitations(
              assistant.citations,
              payload.tool.citations
            );
          }
          if (Array.isArray(payload.timeline)) {
            assistant.timeline = payload.timeline;
          }
          if (payload.current_status) {
            assistant.currentStatus = payload.current_status;
          }
          setComposerStatus(assistant.currentStatus);
          renderAll();
          break;
        }
        case "evaluation": {
          if (payload.evaluation) {
            assistant.evaluations.push(payload.evaluation);
          }
          if (Array.isArray(payload.timeline)) {
            assistant.timeline = payload.timeline;
          }
          if (payload.current_status) {
            assistant.currentStatus = payload.current_status;
          }
          setComposerStatus(assistant.currentStatus);
          renderAll();
          break;
        }
        case "correction": {
          if (payload.correction) {
            assistant.corrections.push(payload.correction);
          }
          if (Array.isArray(payload.timeline)) {
            assistant.timeline = payload.timeline;
          }
          if (payload.current_status) {
            assistant.currentStatus = payload.current_status;
          }
          setComposerStatus(assistant.currentStatus);
          renderAll();
          break;
        }
        case "final": {
          if (payload.assistant) {
            const finalAssistant = normalizeAssistant(payload.assistant);
            finalAssistant.citations = mergeCitations(
              assistant.citations,
              finalAssistant.citations
            );
            Object.assign(assistant, finalAssistant);
          }
          if (payload.session_id) {
            state.sessionId = payload.session_id;
            storage.set(STORAGE_SESSION, state.sessionId);
          }
          finalReceived = true;
          setComposerStatus("");
          setConnection("online");
          renderAll({ scroll: true });
          break;
        }
        case "error": {
          if (payload.assistant) {
            Object.assign(assistant, normalizeAssistant(payload.assistant));
          } else {
            assistant.pending = false;
            assistant.verification = "failed";
            assistant.verificationLabel = "Failed";
            assistant.content =
              payload.message || "The agent encountered an error.";
            assistant.issues = [assistant.content];
            failRunningTimeline(assistant);
          }
          finalReceived = true;
          setComposerStatus("");
          renderAll({ scroll: true });
          showToast(payload.message || "The agent encountered an error.");
          break;
        }
        default:
          break;
      }
    };

    const processBlock = (block) => {
      let event = "message";
      const dataLines = [];
      for (const line of block.split(/\r?\n/)) {
        if (line.startsWith("event:")) {
          event = line.slice(6).trim();
        } else if (line.startsWith("data:")) {
          dataLines.push(line.slice(5).trimStart());
        }
      }
      if (!dataLines.length) return;
      let payload;
      try {
        payload = JSON.parse(dataLines.join("\n"));
      } catch (_) {
        return;
      }
      applyEvent(event, payload);
    };

    try {
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        let boundary = buffer.indexOf("\n\n");
        while (boundary >= 0) {
          const block = buffer.slice(0, boundary);
          buffer = buffer.slice(boundary + 2);
          processBlock(block);
          boundary = buffer.indexOf("\n\n");
        }
      }

      if (!finalReceived && buffer.trim()) {
        processBlock(buffer);
      }
      if (!finalReceived) {
        throw new Error("The connection ended before the agent finished.");
      }
    } finally {
      try {
        await reader.cancel();
      } catch (_) {
        /* the stream may already be closed */
      }
    }
  }

  // ---------------------------------------------------------------------
  // Session controls
  // ---------------------------------------------------------------------

  async function newChat() {
    if (state.streaming) {
      showToast("Wait for the current answer to finish.");
      return;
    }
    closeSidebar();

    const oldSession = state.sessionId;
    state.sessionId = null;
    state.messages = [];
    storage.remove(STORAGE_SESSION);
    renderAll({ scroll: true });

    if (oldSession) {
      try {
        await api(`/api/session/${encodeURIComponent(oldSession)}`, {
          method: "DELETE",
        });
      } catch (_) {
        /* the local reset still works if the server is unreachable */
      }
    }

    try {
      await initSession();
      showToast("New conversation started.");
    } catch (error) {
      setConnection("offline");
      showToast(error.message || "Could not start a new conversation.");
    }
  }

  // ---------------------------------------------------------------------
  // Events and boot
  // ---------------------------------------------------------------------

  function bindEvents() {
    dom.composer.addEventListener("submit", (event) => {
      event.preventDefault();
      sendMessage(dom.input.value);
    });

    dom.input.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        dom.composer.requestSubmit();
      }
    });

    dom.input.addEventListener("input", autoResize);

    dom.demoToggle.addEventListener("change", () => {
      state.demoMode = dom.demoToggle.checked;
      storage.set(STORAGE_DEMO, String(state.demoMode));
      syncDemoUI();
      showToast(
        state.demoMode
          ? "Self-correction demo enabled."
          : "Self-correction demo disabled."
      );
    });

    dom.newChat.addEventListener("click", newChat);
    dom.newChatHeader.addEventListener("click", newChat);
    dom.menuButton.addEventListener("click", () => {
      if (dom.body.classList.contains("sidebar-open")) {
        closeSidebar();
      } else {
        openSidebar();
      }
    });
    dom.backdrop.addEventListener("click", closeSidebar);

    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") closeSidebar();
    });

    document.querySelectorAll("[data-prompt]").forEach((button) => {
      button.addEventListener("click", () => {
        fillPrompt(button.dataset.prompt || "");
      });
    });

    window.addEventListener("resize", () => {
      autoResize();
      if (window.innerWidth > 980) closeSidebar();
    });
  }

  async function boot() {
    bindEvents();
    syncDemoUI();
    autoResize();
    setConnection("connecting");

    try {
      await initSession();
    } catch (error) {
      setConnection("offline");
      showToast(
        error.message ||
          "Could not connect to the agent server. Start it with python web_app.py."
      );
    }
  }

  boot();
})();
