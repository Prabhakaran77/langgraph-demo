# NEXUS React Client

React + TypeScript + Vite client for the NEXUS VPN support agent. It uses the
frozen HTTP/SSE contract in [`../docs/API_CONTRACT.md`](../docs/API_CONTRACT.md)
and leaves the original vanilla UI untouched as a fallback.

## Run locally

From the repository root, start the backend:

```bash
source .venv/bin/activate
python web_app.py
# http://127.0.0.1:8000
```

In a second terminal, start the client:

```bash
cd frontend
npm install
npm run dev
# http://127.0.0.1:5173
```

Vite proxies `/api`, `/health`, and `/static` to `http://127.0.0.1:8000`, so no
API base URL or frontend secret is required. The sidebar's **Open legacy UI**
link opens the vanilla client on port 8000 for parity checks.

## Scripts

| Command | Purpose |
| --- | --- |
| `npm run dev` | Development server with proxy and HMR |
| `npm run build` | Type-check (`tsc -b`) and production build |
| `npm run lint` | Oxlint |
| `npm test` | Vitest public-contract normalizer tests |
| `npm run preview` | Preview the production build |

## Implemented

- session bootstrap and history restore from `POST /api/session`
- streamed chat via `fetch` + SSE parsing of `POST /api/chat`
- versioned `activity` events plus the existing timeline
- friendly activity timeline, tool cards, and verification badges
- safe Markdown rendering without raw HTML injection
- cancellation, retry, and user-safe error states
- local conversation list with restore and delete
- responsive sidebar and mobile layout
- backend demo-mode switch
- source citation cards from retrieved chunks (document, section, page, snippet,
  score) and retrieval metadata in tool cards; no sources are fabricated
- P0-3 public contract normalizers: unknown tools denied, evaluator internals
  dropped, KB summaries/evidence allowlisted (Vitest)

## Parity status (E-03, partial)

Verified: live turn with 4 activity steps and 1 tool card, verification badge,
network abort + retry, reload history, new conversation, demo toggle, and
390/1440 layouts. Lint and production build pass. Evidence:
[`../reports/m3_ui_parity_2026-12-11.json`](../reports/m3_ui_parity_2026-12-11.json)
and [`../EXPERIMENTS.md`](../EXPERIMENTS.md).

Not yet verified: full accessibility audit, M4 citation cards in a browser smoke
(contract/build only), approval cards in the React client, durable history across
restarts, automatic stream resume, cross-browser matrix, and long-conversation
performance.

## Not yet implemented (React preview)

- approval cards (the backend and vanilla UI support them)
- durable server-side conversation history in this client
- token-level streaming (the API emits terminal and activity events only)

Authentication and authorization are enforced by the backend; this preview has
no separate login UI.

## Checks

```bash
npm run lint
npm run build
npm test
```

Before switching the default UI, both clients must pass the same API/SSE parity
checks. Until then, the vanilla UI remains the fallback.
