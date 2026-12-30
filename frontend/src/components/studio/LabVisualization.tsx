import type { ReactNode } from 'react'

import type { PlaygroundResult } from '../../api/playground'
import {
  formatDateTime,
  formatMs,
  formatPercent,
  humanizeKey,
  layoutWorkflowGraph,
  valueText,
} from '../../lib/studio'
import {
  asArray,
  asBoolRecord,
  asNumber,
  asNumberRecord,
  asRecord,
  asText,
  formatDelta,
  formatMetricValue,
} from '../../lib/playground'
import { StudioPill } from './StudioUi'
import {
  EvidencePill,
  JsonBlock,
  PgEmpty,
} from './PlaygroundUi'

function BarRow({
  label,
  value,
  max,
  display,
}: {
  label: string
  value: number
  max: number
  display?: string
}) {
  const width = max > 0 ? Math.max(0, Math.min(100, (value / max) * 100)) : 0
  return (
    <div className="pg-bar-row">
      <span className="pg-bar-row__label">{label}</span>
      <div className="pg-bar-track" aria-hidden="true">
        <div className="pg-bar-fill" style={{ width: `${width}%` }} />
      </div>
      <span className="pg-bar-row__value">
        {display ?? formatMetricValue(value)}
      </span>
    </div>
  )
}

function Tile({
  label,
  value,
  unit,
  evidence,
  hint,
}: {
  label: string
  value: ReactNode
  unit?: string
  evidence?: 'actual' | 'estimated' | 'simulated'
  hint?: string
}) {
  return (
    <div className="pg-tile">
      <span className="pg-tile__label">
        {label}
        {evidence ? <EvidencePill kind={evidence} /> : null}
      </span>
      <strong>{value}</strong>
      {unit ? <small>{unit}</small> : null}
      {hint ? <small>{hint}</small> : null}
    </div>
  )
}

// ---------------------------------------------------------------------------
// LLM Internals & Inference
// ---------------------------------------------------------------------------

export function LlmInternalsVisualization({
  payload,
}: {
  payload: Record<string, unknown>
}) {
  const tokenization = asRecord(payload.tokenization)
  const tokens = asArray(tokenization.tokens)
  const sampling = asRecord(payload.sampling)
  const firstStep = asRecord(sampling.first_step)
  const candidates = asArray(firstStep.top_candidates)
  const steps = asArray(sampling.steps)
  const generation = asRecord(payload.generation)
  const kvCache = asRecord(payload.kv_cache)
  const context = asRecord(payload.context)
  const tokenCount = asNumber(tokenization.count) ?? tokens.length
  const contextUtil =
    typeof context.utilization === 'number' ? context.utilization : 0
  const maxCandidate = Math.max(
    0,
    ...candidates.map((item) => asNumber(asRecord(item).probability) ?? 0),
  )
  return (
    <div className="pg-viz">
      <div className="pg-tile-grid">
        <Tile
          label="Prompt tokens"
          value={formatMetricValue(tokenCount, 'tokens')}
          evidence={tokenization.actual ? 'actual' : 'simulated'}
          hint={asText(tokenization.encoding, 'unknown encoding')}
        />
        <Tile
          label="Output tokens"
          value={formatMetricValue(asNumber(generation.output_tokens))}
          evidence="simulated"
          hint={asText(generation.label)}
        />
        <Tile
          label="KV cache"
          value={formatMetricValue(asNumber(kvCache.total_mb), 'MB')}
          evidence="estimated"
          hint={`${asText(kvCache.precision)} · ${formatMetricValue(asNumber(kvCache.bytes_per_token), 'bytes')}/token`}
        />
        <Tile
          label="Context window"
          value={formatPercent(contextUtil, 2)}
          evidence="estimated"
          hint={`${formatMetricValue(asNumber(context.tokens_used))} / ${formatMetricValue(asNumber(context.window))} tokens`}
        />
      </div>

      <section className="pg-subsection">
        <h4>
          Actual tokenization{' '}
          <EvidencePill kind={tokenization.actual ? 'actual' : 'simulated'} />
        </h4>
        <p className="pg-muted">
          {asText(tokenization.encoding)} · {tokens.length} token(s) shown
          {tokenization.truncated ? ' (truncated)' : ''}
        </p>
        <div className="pg-token-list">
          {tokens.slice(0, 48).map((raw, index) => {
            const token = asRecord(raw)
            return (
              <span
                className="pg-token-chip"
                key={`${asText(token.index)}-${index}`}
                title={`id ${asText(token.id)} · ${asText(token.text)}`}
              >
                {asText(token.text) || '␣'}
              </span>
            )
          })}
        </div>
      </section>

      <section className="pg-subsection">
        <h4>
          Simulated sampling{' '}
          <EvidencePill kind="simulated" />
        </h4>
        <p className="pg-muted">{asText(sampling.label)}</p>
        <p className="pg-mono">
          temperature {valueText(sampling.temperature)} · top_k{' '}
          {valueText(sampling.top_k)} · top_p {valueText(sampling.top_p)}
        </p>
        {candidates.length ? (
          <div className="pg-bars">
            {candidates.map((raw, index) => {
              const candidate = asRecord(raw)
              const probability = asNumber(candidate.probability) ?? 0
              return (
                <BarRow
                  key={`${asText(candidate.token)}-${index}`}
                  label={`“${asText(candidate.token)}”`}
                  value={probability}
                  max={maxCandidate}
                  display={formatPercent(probability, 1)}
                />
              )
            })}
          </div>
        ) : null}
        {steps.length ? (
          <div className="pg-chip-row">
            {steps.slice(0, 16).map((raw, index) => {
              const step = asRecord(raw)
              return (
                <span className="pg-mini-chip" key={index}>
                  <strong>{asText(step.chosen)}</strong>{' '}
                  {formatPercent(step.probability, 1)}
                </span>
              )
            })}
          </div>
        ) : null}
        <div className="pg-text-box">
          <small>Simulated text</small>
          <pre>{asText(sampling.simulated_text)}</pre>
        </div>
      </section>

      <section className="pg-subsection">
        <h4>Generation</h4>
        <div className="pg-badge-row">
          <StudioPill tone="info">{asText(generation.source, 'unknown')}</StudioPill>
          <StudioPill>
            provider: {asText(generation.provider, 'none') || 'none'}
          </StudioPill>
          {generation.fallback_reason ? (
            <StudioPill tone="warn">
              fallback: {asText(generation.fallback_reason)}
            </StudioPill>
          ) : null}
        </div>
        <p className="pg-muted">{asText(generation.label)}</p>
        <div className="pg-text-box">
          <small>{asText(generation.label) || 'Generated text'}</small>
          <pre>{asText(generation.text, '(empty)')}</pre>
        </div>
      </section>

      <section className="pg-subsection">
        <h4>
          Estimated inference cost <EvidencePill kind="estimated" />
        </h4>
        <p className="pg-muted">
          {asText(kvCache.profile_label, asText(kvCache.profile))} ·{' '}
          {asText(kvCache.formula)}
        </p>
        <div className="pg-tile-grid">
          <Tile
            label="KV tokens"
            value={formatMetricValue(asNumber(kvCache.tokens))}
            hint={`batch ${valueText(kvCache.batch_size)}`}
          />
          <Tile
            label="KV cache size"
            value={formatMetricValue(asNumber(kvCache.total_mb), 'MB')}
            hint={`${formatMetricValue(asNumber(kvCache.total_bytes), 'bytes')}`}
          />
          <Tile
            label="Estimated FLOPs"
            value={`${formatMetricValue(asNumber(kvCache.estimated_flops_billions))} B`}
            hint={asText(kvCache.flops_formula)}
          />
          <Tile
            label="Context utilization"
            value={formatPercent(contextUtil, 2)}
            hint={`window ${formatMetricValue(asNumber(context.window))}`}
          />
        </div>
      </section>
    </div>
  )
}

// ---------------------------------------------------------------------------
// RAG Engineering
// ---------------------------------------------------------------------------

export function RagEngineeringVisualization({
  payload,
}: {
  payload: Record<string, unknown>
}) {
  const hits = asArray(payload.hits)
  const gold = asRecord(payload.gold_evaluation)
  const goldMetrics = asNumberRecord(gold.metrics)
  const comparison = asRecord(payload.comparison)
  const compareHits = asArray(comparison.hits)
  const compareGold = asRecord(comparison.gold)
  const compareMetrics = asNumberRecord(compareGold.metrics)
  const deltas = asNumberRecord(comparison.metric_deltas)
  const corpus = asRecord(payload.corpus)
  const failures = asArray(payload.failures)
  const deltaRows = Object.entries(deltas).filter(
    ([, value]) => Math.abs(value) > 1e-9,
  )
  return (
    <div className="pg-viz">
      <div className="pg-tile-grid">
        <Tile
          label="Hits returned"
          value={formatMetricValue(asArray(payload.hits).length)}
          evidence="actual"
          hint={`candidate pool ${formatMetricValue(asNumber(payload.candidate_count))}`}
        />
        <Tile
          label="Access-denied chunks"
          value={formatMetricValue(asNumber(payload.denied_count))}
          evidence="actual"
          hint="Filtered by caller access policy"
        />
        <Tile
          label="Query latency"
          value={formatMs(asNumber(payload.query_latency_ms))}
          evidence="actual"
          hint={`${asText(payload.strategy)} · ${asText(payload.backend)}`}
        />
        <Tile
          label="Corpus"
          value={formatMetricValue(asNumber(corpus.chunk_count))}
          unit="chunks"
          evidence="actual"
          hint={`${formatMetricValue(asNumber(corpus.document_count))} docs · ${asText(corpus.chunk_strategy)}`}
        />
      </div>

      <section className="pg-subsection">
        <h4>Query and authorized hits</h4>
        <p className="pg-query">{asText(payload.query)}</p>
        {hits.length ? (
          <ol className="pg-hit-list">
            {hits.map((raw, index) => {
              const hit = asRecord(raw)
              return (
                <li className="pg-hit" key={`${asText(hit.chunk_id)}-${index}`}>
                  <div className="pg-hit__head">
                    <span className="pg-rank">#{valueText(hit.rank, String(index + 1))}</span>
                    <strong>{asText(hit.title, asText(hit.document_id))}</strong>
                    <StudioPill tone="info">
                      score {formatMetricValue(asNumber(hit.score))}
                    </StudioPill>
                    <StudioPill>{asText(hit.backend, 'retriever')}</StudioPill>
                  </div>
                  <p className="pg-hit__section">{asText(hit.section)}</p>
                  <p className="pg-hit__snippet">{asText(hit.snippet)}</p>
                </li>
              )
            })}
          </ol>
        ) : (
          <PgEmpty title="No authorized hits returned." />
        )}
      </section>

      <section className="pg-subsection">
        <h4>
          Gold-set evaluation{' '}
          {gold.available ? <EvidencePill kind="actual" /> : null}
        </h4>
        {gold.available ? (
          <>
            <div className="pg-badge-row">
              <StudioPill>{asText(gold.dataset_id, 'dataset')}</StudioPill>
              <StudioPill>{asText(gold.version, 'version')}</StudioPill>
              <StudioPill tone={gold.labels_reviewed ? 'ok' : 'warn'}>
                {gold.labels_reviewed ? 'Labels reviewed' : 'Provisional labels'}
              </StudioPill>
              <StudioPill>{asText(gold.status, 'status')}</StudioPill>
            </div>
            {!gold.labels_reviewed ? (
              <p className="pg-muted">
                Labels are provisional and not human-reviewed; treat Recall@k as
                a regression signal, not production quality evidence.
              </p>
            ) : null}
            <div className="pg-kv-grid">
              {Object.entries(goldMetrics).map(([key, value]) => (
                <div className="pg-kv-cell" key={key}>
                  <span>{humanizeKey(key)}</span>
                  <strong>{formatMetricValue(value)}</strong>
                </div>
              ))}
            </div>
          </>
        ) : (
          <PgEmpty title="Gold evaluation not available for this run." />
        )}
      </section>

      {Object.keys(comparison).length && comparison.strategy ? (
        <section className="pg-subsection">
          <h4>Strategy comparison: {asText(comparison.strategy)}</h4>
          <div className="pg-badge-row">
            <StudioPill>
              {formatMs(asNumber(comparison.query_latency_ms))}
            </StudioPill>
            <StudioPill>
              {compareHits.length} hit(s)
            </StudioPill>
            <StudioPill>
              {formatMetricValue(asNumber(comparison.denied_count))} denied
            </StudioPill>
          </div>
          {compareGold.available ? (
            <div className="pg-table-scroll">
              <table className="pg-table pg-table--compact">
                <thead>
                  <tr>
                    <th>Gold metric</th>
                    <th>Selected ({asText(payload.backend)})</th>
                    <th>Comparison ({asText(comparison.backend)})</th>
                    <th>Delta</th>
                  </tr>
                </thead>
                <tbody>
                  {Array.from(
                    new Set([
                      ...Object.keys(goldMetrics),
                      ...Object.keys(compareMetrics),
                      ...Object.keys(deltas),
                    ]),
                  )
                    .filter((key) => key in goldMetrics || key in compareMetrics)
                    .map((key) => (
                      <tr key={key}>
                        <td>{humanizeKey(key)}</td>
                        <td>{formatMetricValue(goldMetrics[key])}</td>
                        <td>{formatMetricValue(compareMetrics[key])}</td>
                        <td>
                          {key in deltas ? formatDelta(deltas[key]) : '—'}
                        </td>
                      </tr>
                    ))}
                </tbody>
              </table>
            </div>
          ) : null}
          {compareHits.length ? (
            <ol className="pg-hit-list pg-hit-list--compact">
              {compareHits.slice(0, 3).map((raw, index) => {
                const hit = asRecord(raw)
                return (
                  <li
                    className="pg-hit"
                    key={`${asText(hit.chunk_id)}-${index}`}
                  >
                    <div className="pg-hit__head">
                      <span className="pg-rank">#{index + 1}</span>
                      <strong>{asText(hit.title, asText(hit.document_id))}</strong>
                      <StudioPill>
                        {formatMetricValue(asNumber(hit.score))}
                      </StudioPill>
                    </div>
                  </li>
                )
              })}
            </ol>
          ) : null}
          {deltaRows.length ? (
            <p className="pg-muted">
              Non-zero deltas:{' '}
              {deltaRows
                .map(([key, value]) => `${humanizeKey(key)} ${formatDelta(value)}`)
                .join(' · ')}
            </p>
          ) : null}
        </section>
      ) : null}

      {failures.length ? (
        <section className="pg-subsection">
          <h4>Failures ({failures.length})</h4>
          <ul className="pg-list">
            {failures.map((raw, index) => (
              <li key={index}>
                {typeof raw === 'string' ? raw : valueText(raw)}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </div>
  )
}

// ---------------------------------------------------------------------------
// Agent Engineering
// ---------------------------------------------------------------------------

export function AgentEngineeringVisualization({
  payload,
}: {
  payload: Record<string, unknown>
}) {
  const graph = asRecord(payload.graph)
  const layout = layoutWorkflowGraph(
    asArray(graph.nodes).map((raw) => {
      const node = asRecord(raw)
      return {
        id: asText(node.id),
        name: asText(node.label, asText(node.id)),
        type: asText(node.type, 'node'),
      }
    }),
    asArray(graph.edges).map((raw) => {
      const edge = asRecord(raw)
      return {
        source: asText(edge.source),
        target: asText(edge.target),
        conditional: Boolean(edge.conditional),
        label: asText(edge.label),
      }
    }),
  )
  const visited = asArray(payload.visited_nodes).map((item) => asText(item))
  const observations = asArray(payload.observations)
  const knowledge = asRecord(payload.knowledge)
  const hits = asArray(knowledge.hits)
  const guardrail = asRecord(payload.guardrail)
  const provider = asRecord(payload.provider)
  const critique = asRecord(payload.critique)
  const initialCritique = asRecord(payload.initial_critique)
  const plan = asArray(payload.plan)
  const issues = asArray(critique.issues).map((item) => asText(item))
  return (
    <div className="pg-viz">
      <div className="pg-tile-grid">
        <Tile
          label="Topology"
          value={asText(payload.topology, '—')}
          evidence="actual"
          hint={`${formatMetricValue(asNumber(payload.step_count))} step(s) · max ${formatMetricValue(asNumber(payload.max_steps))}`}
        />
        <Tile
          label="Nodes visited"
          value={formatMetricValue(visited.length)}
          evidence="actual"
        />
        <Tile
          label="Knowledge hits"
          value={formatMetricValue(hits.length)}
          evidence="actual"
          hint={`${formatMetricValue(asNumber(knowledge.denied_count))} denied`}
        />
        <Tile
          label="Critique"
          value={critique.passed ? 'Passed' : 'Needs revision'}
          evidence="actual"
          hint={`word count ${formatMetricValue(asNumber(critique.word_count))}`}
        />
      </div>

      <section className="pg-subsection">
        <h4>LangGraph topology</h4>
        {layout.nodes.length ? (
          <div className="studio__graph-scroll">
            <svg
              className="studio__graph pg-graph"
              width={layout.width}
              height={layout.height}
              viewBox={`0 0 ${layout.width} ${layout.height}`}
              role="img"
              aria-label={`${asText(payload.topology)} agent topology graph`}
            >
              {layout.edges.map((edge, index) => (
                <g
                  key={`${edge.source}-${edge.target}-${index}`}
                  className={
                    edge.conditional
                      ? 'studio__graph-edge studio__graph-edge--conditional'
                      : 'studio__graph-edge'
                  }
                >
                  <path d={edge.path} />
                  {edge.label ? (
                    <text x={edge.labelX} y={edge.labelY} textAnchor="middle">
                      {edge.label}
                    </text>
                  ) : null}
                </g>
              ))}
              {layout.nodes.map((node) => (
                <g className="studio__graph-node" key={node.id}>
                  <rect
                    x={node.x}
                    y={node.y}
                    width={node.width}
                    height={node.height}
                    rx={10}
                  />
                  <text
                    className="studio__graph-node-name"
                    x={node.x + 12}
                    y={node.y + 24}
                  >
                    {node.name}
                  </text>
                  <text
                    className="studio__graph-node-type"
                    x={node.x + 12}
                    y={node.y + 41}
                  >
                    {node.type}
                  </text>
                </g>
              ))}
            </svg>
          </div>
        ) : (
          <PgEmpty title="No graph nodes reported." />
        )}
        <div className="pg-chip-row">
          {visited.map((node, index) => (
            <span className="pg-mini-chip" key={`${node}-${index}`}>
              {index + 1}. {node}
            </span>
          ))}
        </div>
      </section>

      <section className="pg-subsection">
        <h4>Provider, guardrail, and category</h4>
        <div className="pg-badge-row">
          <StudioPill tone={provider.used ? 'ok' : 'info'}>
            {provider.used ? 'Live provider used' : 'Deterministic local rules'}
          </StudioPill>
          {provider.fallback_reason ? (
            <StudioPill tone="warn">
              fallback: {asText(provider.fallback_reason)}
            </StudioPill>
          ) : null}
          <StudioPill tone={guardrail.allowed ? 'ok' : 'danger'}>
            guardrail {guardrail.allowed ? 'allowed' : 'blocked'} (risk{' '}
            {asText(guardrail.risk, 'unknown')})
          </StudioPill>
          <StudioPill>category {asText(payload.category, '—')}</StudioPill>
          {guardrail.pii_redacted ? (
            <StudioPill tone="warn">PII redacted</StudioPill>
          ) : null}
        </div>
        {asArray(guardrail.reasons).length ? (
          <ul className="pg-list">
            {asArray(guardrail.reasons).map((reason, index) => (
              <li key={index}>{asText(reason)}</li>
            ))}
          </ul>
        ) : null}
        {plan.length ? (
          <ol className="pg-list">
            {plan.map((step, index) => (
              <li key={index}>{valueText(step)}</li>
            ))}
          </ol>
        ) : null}
      </section>

      <section className="pg-subsection">
        <h4>Tool observations</h4>
        {observations.length ? (
          <div className="pg-table-scroll">
            <table className="pg-table pg-table--compact">
              <thead>
                <tr>
                  <th>#</th>
                  <th>Tool</th>
                  <th>Summary</th>
                </tr>
              </thead>
              <tbody>
                {observations.slice(0, 24).map((raw, index) => {
                  const item = asRecord(raw)
                  return (
                    <tr key={index}>
                      <td>{index + 1}</td>
                      <td>{asText(item.tool, '—')}</td>
                      <td>{asText(item.summary, '—')}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        ) : (
          <PgEmpty title="No tool observations recorded." />
        )}
      </section>

      {hits.length ? (
        <section className="pg-subsection">
          <h4>Authorized knowledge hits</h4>
          <ol className="pg-hit-list pg-hit-list--compact">
            {hits.slice(0, 6).map((raw, index) => {
              const hit = asRecord(raw)
              return (
                <li className="pg-hit" key={`${asText(hit.chunk_id)}-${index}`}>
                  <div className="pg-hit__head">
                    <span className="pg-rank">#{index + 1}</span>
                    <strong>{asText(hit.title, asText(hit.document_id))}</strong>
                    <StudioPill>
                      {formatMetricValue(asNumber(hit.score))}
                    </StudioPill>
                  </div>
                  <p className="pg-hit__section">{asText(hit.section)}</p>
                </li>
              )
            })}
          </ol>
        </section>
      ) : null}

      <section className="pg-subsection">
        <h4>Draft, critique, and final output</h4>
        <div className="pg-two-col">
          <div className="pg-text-box">
            <small>
              Initial draft · score{' '}
              {formatMetricValue(asNumber(initialCritique.score))} ·{' '}
              {initialCritique.passed ? 'passed' : 'issues found'}
            </small>
            <pre>{asText(payload.initial_draft, '(empty)')}</pre>
          </div>
          <div className="pg-text-box">
            <small>
              Final · critique score{' '}
              {formatMetricValue(asNumber(critique.score))} ·{' '}
              {critique.passed ? 'passed' : 'issues found'}
            </small>
            <pre>{asText(payload.final, '(empty)')}</pre>
          </div>
        </div>
        {issues.length ? (
          <ul className="pg-list">
            {issues.map((issue, index) => (
              <li key={index}>{issue}</li>
            ))}
          </ul>
        ) : null}
        <p className="pg-muted">{asText(payload.label)}</p>
      </section>
    </div>
  )
}

// ---------------------------------------------------------------------------
// LLM Evaluation & Optimization
// ---------------------------------------------------------------------------

export function EvaluationOptimizationVisualization({
  payload,
}: {
  payload: Record<string, unknown>
}) {
  const gate = asRecord(payload.release_gate)
  const gateChecks = asBoolRecord(gate.checks)
  const gateSummary = asNumberRecord(gate.summary)
  const answers = asRecord(payload.answers)
  const baseline = asRecord(answers.baseline)
  const candidate = asRecord(answers.candidate)
  const answerMetrics = {
    ...asNumberRecord(baseline.metrics),
    ...asNumberRecord(candidate.metrics),
  }
  const baselineMetrics = asNumberRecord(baseline.metrics)
  const candidateMetrics = asNumberRecord(candidate.metrics)
  const answerDeltas = asNumberRecord(answers.deltas)
  const answerCases = asArray(answers.cases)
  const answerFailures = asArray(answers.failures)
  const retrieval = asRecord(payload.retrieval)
  const retrievalBaseline = asRecord(retrieval.baseline)
  const retrievalCandidate = asRecord(retrieval.candidate)
  const rBaseMetrics = asNumberRecord(retrievalBaseline.metrics)
  const rCandMetrics = asNumberRecord(retrievalCandidate.metrics)
  const rDeltas = asNumberRecord(retrieval.deltas)
  const rCases = asArray(retrieval.cases)
  const rFailures = asArray(retrieval.failures)
  const suggestions = asArray(payload.suggestions).map((item) => asText(item))
  return (
    <div className="pg-viz">
      <div className="pg-tile-grid">
        <Tile
          label="Release gate"
          value={gate.passed ? 'Passed' : 'Blocked'}
          evidence="actual"
          hint={asText(payload.dataset_scope)}
        />
        <Tile
          label="Candidate faithfulness"
          value={formatMetricValue(candidateMetrics.faithfulness)}
          evidence="actual"
          hint={`${formatDelta(answerDeltas.faithfulness)} vs baseline`}
        />
        <Tile
          label="High-risk answers"
          value={formatPercent(candidate.high_risk_ratio, 1)}
          evidence="actual"
          hint={`baseline ${formatPercent(baseline.high_risk_ratio, 1)}`}
        />
        <Tile
          label="Candidate recall@5"
          value={formatMetricValue(rCandMetrics.recall_at_5)}
          evidence="actual"
          hint={`${formatDelta(rDeltas.recall_at_5)} vs baseline`}
        />
      </div>

      <section className="pg-subsection">
        <h4>Release gate checks</h4>
        <div className="pg-badge-row">
          {Object.entries(gateChecks).map(([key, passed]) => (
            <StudioPill key={key} tone={passed ? 'ok' : 'danger'}>
              {humanizeKey(key)}: {passed ? 'pass' : 'fail'}
            </StudioPill>
          ))}
        </div>
        <div className="pg-kv-grid">
          {Object.entries(gateSummary).map(([key, value]) => (
            <div className="pg-kv-cell" key={key}>
              <span>{humanizeKey(key)}</span>
              <strong>{formatMetricValue(value)}</strong>
            </div>
          ))}
        </div>
        {Object.keys(gateSummary).length === 0 ? (
          <PgEmpty title="No release gate summary returned." />
        ) : null}
      </section>

      <section className="pg-subsection">
        <h4>
          Answer quality: {asText(candidate.strategy, 'candidate')} vs{' '}
          {asText(baseline.strategy, 'baseline')}
        </h4>
        <div className="pg-table-scroll">
          <table className="pg-table pg-table--compact">
            <thead>
              <tr>
                <th>Metric</th>
                <th>Baseline ({asText(baseline.strategy)})</th>
                <th>Candidate ({asText(candidate.strategy)})</th>
                <th>Delta</th>
              </tr>
            </thead>
            <tbody>
              {Object.keys(answerMetrics).map((key) => (
                <tr key={key}>
                  <td>{humanizeKey(key)}</td>
                  <td>{formatMetricValue(baselineMetrics[key])}</td>
                  <td>{formatMetricValue(candidateMetrics[key])}</td>
                  <td>
                    {key in answerDeltas ? formatDelta(answerDeltas[key]) : '—'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="pg-badge-row">
          {Object.entries(asNumberRecord(baseline.risk_counts)).map(
            ([risk, count]) => (
              <StudioPill
                key={`b-${risk}`}
                tone={risk === 'high' ? 'danger' : risk === 'medium' ? 'warn' : 'ok'}
              >
                baseline {risk}: {count}
              </StudioPill>
            ),
          )}
          {Object.entries(asNumberRecord(candidate.risk_counts)).map(
            ([risk, count]) => (
              <StudioPill
                key={`c-${risk}`}
                tone={risk === 'high' ? 'danger' : risk === 'medium' ? 'warn' : 'ok'}
              >
                candidate {risk}: {count}
              </StudioPill>
            ),
          )}
        </div>
      </section>

      {answerCases.length ? (
        <section className="pg-subsection">
          <h4>Answer cases ({answerCases.length})</h4>
          <div className="pg-table-scroll">
            <table className="pg-table pg-table--compact">
              <thead>
                <tr>
                  <th>#</th>
                  <th>Question</th>
                  <th>Baseline answer</th>
                  <th>Candidate answer</th>
                  <th>Result</th>
                </tr>
              </thead>
              <tbody>
                {answerCases.map((raw, index) => {
                  const item = asRecord(raw)
                  const failures = asArray(item.failure_reasons)
                    .map((entry) => asText(entry))
                    .join(', ')
                  return (
                    <tr key={index}>
                      <td>{valueText(item.index, String(index + 1))}</td>
                      <td>{asText(item.question)}</td>
                      <td>{asText(item.baseline_answer, '—')}</td>
                      <td>{asText(item.candidate_answer, '—')}</td>
                      <td>
                        <StudioPill tone={item.passed ? 'ok' : 'warn'}>
                          {item.passed ? 'Passed' : 'Needs work'}
                        </StudioPill>
                        {failures ? (
                          <small className="pg-cell-sub">{failures}</small>
                        ) : null}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}

      <section className="pg-subsection">
        <h4>
          Retrieval quality: {asText(retrievalCandidate.strategy, 'candidate')}{' '}
          vs {asText(retrievalBaseline.strategy, 'baseline')}
        </h4>
        {Object.keys(rCandMetrics).length ? (
          <div className="pg-table-scroll">
            <table className="pg-table pg-table--compact">
              <thead>
                <tr>
                  <th>Metric</th>
                  <th>Baseline ({asText(retrievalBaseline.strategy)})</th>
                  <th>Candidate ({asText(retrievalCandidate.strategy)})</th>
                  <th>Delta</th>
                </tr>
              </thead>
              <tbody>
                {Array.from(
                  new Set([...Object.keys(rBaseMetrics), ...Object.keys(rCandMetrics)]),
                ).map((key) => (
                  <tr key={key}>
                    <td>{humanizeKey(key)}</td>
                    <td>{formatMetricValue(rBaseMetrics[key])}</td>
                    <td>{formatMetricValue(rCandMetrics[key])}</td>
                    <td>{key in rDeltas ? formatDelta(rDeltas[key]) : '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <PgEmpty title="Retrieval benchmark not included in this run." />
        )}
        {rCases.length ? (
          <p className="pg-muted">
            {rCases.length} retrieval case(s) evaluated; candidate latency{' '}
            {formatMs(asNumber(retrievalCandidate.duration_ms))}.{' '}
            {rFailures.length} failure(s) flagged.
          </p>
        ) : null}
      </section>

      {answerFailures.length || rFailures.length || suggestions.length ? (
        <section className="pg-subsection">
          <h4>Failure signals and optimization suggestions</h4>
          {answerFailures.length ? (
            <ul className="pg-list">
              {answerFailures.slice(0, 6).map((raw, index) => (
                <li key={`af-${index}`}>
                  {typeof raw === 'string'
                    ? raw
                    : asText(asRecord(raw).question, valueText(raw))}
                </li>
              ))}
            </ul>
          ) : null}
          {rFailures.length ? (
            <ul className="pg-list">
              {rFailures.slice(0, 6).map((raw, index) => (
                <li key={`rf-${index}`}>
                  {typeof raw === 'string'
                    ? raw
                    : `${asText(asRecord(raw).question, valueText(raw))} — ${asArray(asRecord(raw).failure_reasons)
                        .map((reason) => asText(reason))
                        .join(', ')}`}
                </li>
              ))}
            </ul>
          ) : null}
          {suggestions.length ? (
            <ul className="pg-list">
              {suggestions.map((suggestion, index) => (
                <li key={`sg-${index}`}>{suggestion}</li>
              ))}
            </ul>
          ) : null}
        </section>
      ) : null}
      <p className="pg-muted">{asText(payload.label)}</p>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Memory & Knowledge Systems
// ---------------------------------------------------------------------------

export function MemoryKnowledgeVisualization({
  payload,
}: {
  payload: Record<string, unknown>
}) {
  const coverage = asRecord(payload.coverage)
  const selected = asArray(payload.selected_items)
  const comparison = asArray(payload.strategy_comparison)
  const isolation = asRecord(payload.isolation_probe)
  const store = asRecord(payload.memory_store)
  const contextTokens = asNumber(payload.context_tokens) ?? 0
  const tokenBudget = asNumber(payload.token_budget) ?? 0
  const coveredTerms = asArray(coverage.covered_terms).map((item) => asText(item))
  const missingTerms = asArray(coverage.missing_terms).map((item) => asText(item))
  const expectedTerms = asArray(coverage.expected_terms).map((item) => asText(item))
  const maxCoverage = Math.max(
    1,
    ...comparison.map((raw) => asNumber(asRecord(raw).fact_coverage) ?? 0),
  )
  return (
    <div className="pg-viz">
      <div className="pg-tile-grid">
        <Tile
          label="Strategy"
          value={asText(payload.strategy, '—')}
          evidence="actual"
          hint={asText(payload.selection_mode)}
        />
        <Tile
          label="Expected-fact coverage"
          value={formatPercent(asNumber(coverage.coverage), 1)}
          evidence="actual"
          hint={`${coveredTerms.length} / ${expectedTerms.length} term(s)`}
        />
        <Tile
          label="Context tokens"
          value={`${formatMetricValue(contextTokens)} / ${formatMetricValue(tokenBudget)}`}
          evidence={payload.actual_tokenizer ? 'actual' : 'simulated'}
          hint={asText(payload.token_encoding)}
        />
        <Tile
          label="Isolation probe"
          value={isolation.passed ? 'Passed' : 'Failed'}
          evidence="actual"
          hint={`${formatMetricValue(asNumber(payload.selected_count))} selected · ${formatMetricValue(asNumber(payload.dropped_count))} dropped`}
        />
      </div>

      <section className="pg-subsection">
        <h4>Token-budgeted context assembly</h4>
        <div className="pg-budget-bar" aria-label="Token budget usage">
          <div
            className="pg-budget-bar__fill"
            style={{
              width: `${tokenBudget > 0 ? Math.min(100, (contextTokens / tokenBudget) * 100) : 0}%`,
            }}
          />
        </div>
        <div className="pg-chip-row">
          {expectedTerms.map((term) => {
            const covered = coveredTerms.includes(term)
            return (
              <StudioPill key={term} tone={covered ? 'ok' : 'warn'}>
                {covered ? '✓' : '✗'} {term}
              </StudioPill>
            )
          })}
          {missingTerms.length && !expectedTerms.length
            ? missingTerms.map((term) => (
                <StudioPill key={term} tone="warn">
                  missing: {term}
                </StudioPill>
              ))
            : null}
        </div>
        <div className="pg-text-box">
          <small>Assembled context</small>
          <pre>{asText(payload.context, '(empty)')}</pre>
        </div>
        <ol className="pg-memory-list">
          {selected.map((raw, index) => {
            const item = asRecord(raw)
            return (
              <li key={`${asText(item.turn_id)}-${index}`}>
                <div className="pg-memory-item__head">
                  <StudioPill tone={item.role === 'assistant' ? 'info' : 'muted'}>
                    {asText(item.role, 'turn')}
                  </StudioPill>
                  <span className="pg-muted">
                    {formatMetricValue(asNumber(item.tokens))} token(s) · order{' '}
                    {valueText(item.index, '—')}
                  </span>
                </div>
                <p>{asText(item.content)}</p>
              </li>
            )
          })}
        </ol>
        {selected.length === 0 ? (
          <PgEmpty title="No turns selected into the context window." />
        ) : null}
      </section>

      {comparison.length ? (
        <section className="pg-subsection">
          <h4>Strategy comparison (best: {asText(payload.best_strategy, '—')})</h4>
          <div className="pg-bars">
            {comparison.map((raw) => {
              const row = asRecord(raw)
              const strategy = asText(row.strategy)
              const value = asNumber(row.fact_coverage) ?? 0
              return (
                <BarRow
                  key={strategy}
                  label={`${strategy} · ${formatMetricValue(asNumber(row.context_tokens))} tok`}
                  value={value}
                  max={maxCoverage}
                  display={formatPercent(value, 1)}
                />
              )
            })}
          </div>
          <div className="pg-table-scroll">
            <table className="pg-table pg-table--compact">
              <thead>
                <tr>
                  <th>Strategy</th>
                  <th>Selection mode</th>
                  <th>Items</th>
                  <th>Tokens</th>
                  <th>Coverage</th>
                  <th>Duration</th>
                </tr>
              </thead>
              <tbody>
                {comparison.map((raw) => {
                  const row = asRecord(raw)
                  const strategy = asText(row.strategy)
                  return (
                    <tr
                      key={strategy}
                      className={
                        strategy === asText(payload.best_strategy)
                          ? 'pg-row--best'
                          : undefined
                      }
                    >
                      <td>{strategy}</td>
                      <td>{asText(row.selection_mode)}</td>
                      <td>
                        {formatMetricValue(asNumber(row.selected_count))} /{' '}
                        {formatMetricValue(asNumber(row.dropped_count))} dropped
                      </td>
                      <td>
                        {formatMetricValue(asNumber(row.context_tokens))} /{' '}
                        {formatMetricValue(asNumber(row.token_budget))}
                      </td>
                      <td>{formatPercent(row.fact_coverage, 1)}</td>
                      <td>{formatMs(asNumber(row.duration_ms))}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}

      <section className="pg-subsection">
        <h4>Conversation memory vs persistent knowledge</h4>
        <div className="pg-badge-row">
          <StudioPill tone="info">
            conversation memory:{' '}
            {asText(asRecord(payload.conversation_memory).source, 'transcript')}
          </StudioPill>
          <StudioPill>
            knowledge source:{' '}
            {asText(asRecord(payload.knowledge_sources).source, 'none')}
          </StudioPill>
          {asArray(asRecord(payload.knowledge_sources).hits).length ? (
            <StudioPill tone="ok">
              {asArray(asRecord(payload.knowledge_sources).hits).length}{' '}
              knowledge chunk(s)
            </StudioPill>
          ) : null}
        </div>
        {asArray(asRecord(payload.knowledge_sources).documents).length ? (
          <div className="pg-chip-row">
            {asArray(asRecord(payload.knowledge_sources).documents).map(
              (raw, index) => {
                const doc = asRecord(raw)
                return (
                  <span className="pg-mini-chip" key={index}>
                    {asText(doc.title, asText(doc.filename))}
                  </span>
                )
              },
            )}
          </div>
        ) : (
          <p className="pg-muted">
            No knowledge documents were selected for this run; conversation
            turns above are the only memory input.
          </p>
        )}
        {asArray(asRecord(payload.knowledge_sources).hits).length ? (
          <HitList hits={asArray(asRecord(payload.knowledge_sources).hits)} />
        ) : null}
      </section>

      <section className="pg-subsection">
        <h4>Isolation probe and memory store</h4>
        <div className="pg-badge-row">
          <StudioPill tone={isolation.passed ? 'ok' : 'danger'}>
            {isolation.passed ? 'Isolation passed' : 'Isolation failed'}
          </StudioPill>
          <StudioPill tone={isolation.foreign_visibility_correct ? 'ok' : 'danger'}>
            foreign visibility{' '}
            {isolation.foreign_visibility_correct ? 'correct' : 'incorrect'}
          </StudioPill>
          <StudioPill>{asText(store.backend, 'memory store')}</StudioPill>
          {store.durable_user_memory_modified === false ? (
            <StudioPill tone="info">durable user memory untouched</StudioPill>
          ) : null}
        </div>
        <div className="pg-kv-grid">
          {Object.entries(isolation).map(([key, value]) => (
            <div className="pg-kv-cell" key={key}>
              <span>{humanizeKey(key)}</span>
              <strong>{valueText(value)}</strong>
            </div>
          ))}
        </div>
        <p className="pg-muted">{asText(payload.label)}</p>
        {asArray(payload.vector_ranking).length ? (
          <JsonBlock value={payload.vector_ranking} label="Vector ranking" />
        ) : null}
        {Object.keys(asRecord(payload.graph)).length ? (
          <JsonBlock value={payload.graph} label="Graph extraction" />
        ) : null}
      </section>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Infrastructure & Performance
// ---------------------------------------------------------------------------

export function InfrastructurePerformanceVisualization({
  payload,
}: {
  payload: Record<string, unknown>
}) {
  const environment = asRecord(payload.environment)
  const sections = asRecord(payload.sections)
  const retrieval = asRecord(sections.retrieval)
  const ingestion = asRecord(sections.ingestion)
  const embeddingCache = asRecord(sections.embedding_cache)
  const responseCache = asRecord(sections.response_cache)
  const sequential = asRecord(retrieval.sequential)
  const concurrent = asRecord(retrieval.concurrent)
  const seqQps = asNumber(sequential.qps) ?? 0
  const conQps = asNumber(concurrent.qps) ?? 0
  const maxQps = Math.max(seqQps, conQps, 1)
  const ingestionStrategies = asRecord(ingestion.strategies)
  const embCold = asRecord(embeddingCache.cold)
  const embWarm = asRecord(embeddingCache.warm)
  const respCold = asRecord(responseCache.cold)
  const respWarm = asRecord(responseCache.warm)
  return (
    <div className="pg-viz">
      <div className="pg-tile-grid">
        <Tile
          label="CPU cores"
          value={formatMetricValue(asNumber(environment.cpu_count))}
          evidence="actual"
          hint={`${asText(environment.machine)} · Python ${asText(environment.python_version)}`}
        />
        <Tile
          label="GPU benchmark"
          value={environment.gpu_benchmark_measured ? 'Measured' : 'Not measured'}
          evidence="actual"
          hint={
            environment.gpu_benchmark_measured
              ? ''
              : 'No GPU/vLLM capacity is claimed.'
          }
        />
        <Tile
          label="Retrieval concurrency"
          value={`${formatMetricValue(seqQps)} → ${formatMetricValue(conQps)} QPS`}
          evidence="actual"
          hint={`speedup ${formatMetricValue(asNumber(retrieval.speedup))}x · ${formatMetricValue(asNumber(retrieval.workers))} workers`}
        />
        <Tile
          label="Cache speedups"
          value={`${formatMetricValue(asNumber(embeddingCache.speedup))}x / ${formatMetricValue(asNumber(responseCache.speedup))}x`}
          evidence="actual"
          hint="embedding / response cache"
        />
      </div>
      <p className="pg-muted">{asText(payload.label)}</p>

      {Object.keys(retrieval).length ? (
        <section className="pg-subsection">
          <h4>
            Retrieval concurrency <EvidencePill kind="actual" />
          </h4>
          <p className="pg-muted">{asText(retrieval.label)}</p>
          <div className="pg-bars">
            <BarRow
              label="Sequential QPS"
              value={seqQps}
              max={maxQps}
              display={`${formatMetricValue(seqQps)} QPS`}
            />
            <BarRow
              label="Thread-pool QPS"
              value={conQps}
              max={maxQps}
              display={`${formatMetricValue(conQps)} QPS`}
            />
          </div>
          <div className="pg-kv-grid">
            <div className="pg-kv-cell">
              <span>Sequential p95</span>
              <strong>{formatMs(asNumber(sequential.p95_ms))}</strong>
            </div>
            <div className="pg-kv-cell">
              <span>Thread-pool p95</span>
              <strong>{formatMs(asNumber(concurrent.p95_ms))}</strong>
            </div>
            <div className="pg-kv-cell">
              <span>Correctness</span>
              <strong>{formatPercent(asNumber(retrieval.correctness_rate), 0)}</strong>
            </div>
            <div className="pg-kv-cell">
              <span>Total requests</span>
              <strong>{formatMetricValue(asNumber(retrieval.total_requests))}</strong>
            </div>
          </div>
          <div className="pg-insight">
            <EvidencePill kind="estimated" />{' '}
            <strong>Little&apos;s law ceiling:</strong>{' '}
            {formatMetricValue(asNumber(retrieval.estimated_little_law_ceiling_qps))}{' '}
            QPS — {asText(retrieval.estimate_note)}
          </div>
        </section>
      ) : null}

      {Object.keys(ingestion).length ? (
        <section className="pg-subsection">
          <h4>
            Chunking throughput <EvidencePill kind="actual" />
          </h4>
          <p className="pg-muted">{asText(ingestion.label)}</p>
          <div className="pg-table-scroll">
            <table className="pg-table pg-table--compact">
              <thead>
                <tr>
                  <th>Strategy</th>
                  <th>Chunks / pass</th>
                  <th>Chunks / s</th>
                  <th>Documents / s</th>
                  <th>Duration</th>
                  <th>Stable</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(ingestionStrategies).map(([name, raw]) => {
                  const row = asRecord(raw)
                  return (
                    <tr
                      key={name}
                      className={
                        name === asText(ingestion.fastest_strategy)
                          ? 'pg-row--best'
                          : undefined
                      }
                    >
                      <td>{name}</td>
                      <td>{formatMetricValue(asNumber(row.chunks_per_pass))}</td>
                      <td>{formatMetricValue(asNumber(row.chunks_per_second))}</td>
                      <td>{formatMetricValue(asNumber(row.documents_per_second))}</td>
                      <td>{formatMs(asNumber(row.duration_ms))}</td>
                      <td>{row.stable_chunk_counts ? 'Yes' : 'No'}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          <p className="pg-muted">
            Fastest strategy: {asText(ingestion.fastest_strategy, '—')} ·{' '}
            {formatMetricValue(asNumber(ingestion.documents))} authorized
            document(s) · {formatMetricValue(asNumber(ingestion.repeats))}{' '}
            repeat(s).
          </p>
        </section>
      ) : null}

      {Object.keys(embeddingCache).length ? (
        <section className="pg-subsection">
          <h4>
            Embedding cache (fake hash vectors){' '}
            <EvidencePill kind="actual" />
          </h4>
          <p className="pg-muted">{asText(embeddingCache.label)}</p>
          <div className="pg-kv-grid">
            <div className="pg-kv-cell">
              <span>Cold</span>
              <strong>{formatMs(asNumber(embCold.duration_ms))}</strong>
              <small>
                {formatMetricValue(asNumber(embCold.cache_misses))} misses
              </small>
            </div>
            <div className="pg-kv-cell">
              <span>Warm</span>
              <strong>{formatMs(asNumber(embWarm.duration_ms))}</strong>
              <small>
                {formatMetricValue(asNumber(embWarm.cache_hits_delta))} hits
              </small>
            </div>
            <div className="pg-kv-cell">
              <span>Speedup</span>
              <strong>{formatMetricValue(asNumber(embeddingCache.speedup))}x</strong>
            </div>
            <div className="pg-kv-cell">
              <span>Vectors equal</span>
              <strong>{embeddingCache.vectors_equal ? 'Yes' : 'No'}</strong>
            </div>
          </div>
        </section>
      ) : null}

      {Object.keys(responseCache).length ? (
        <section className="pg-subsection">
          <h4>Response cache</h4>
          <p className="pg-muted">{asText(responseCache.label)}</p>
          <div className="pg-kv-grid">
            <div className="pg-kv-cell">
              <span>Cold per op</span>
              <strong>
                {formatMetricValue(asNumber(respCold.per_op_us))} µs
              </strong>
            </div>
            <div className="pg-kv-cell">
              <span>Warm per op</span>
              <strong>
                {formatMetricValue(asNumber(respWarm.per_op_us))} µs
              </strong>
            </div>
            <div className="pg-kv-cell">
              <span>Speedup</span>
              <strong>{formatMetricValue(asNumber(responseCache.speedup))}x</strong>
            </div>
            <div className="pg-kv-cell">
              <span>Correctness</span>
              <strong>{responseCache.correctness ? 'Yes' : 'No'}</strong>
            </div>
          </div>
        </section>
      ) : null}

      <section className="pg-subsection">
        <h4>Environment and evidence limits</h4>
        <div className="pg-kv-grid">
          <div className="pg-kv-cell">
            <span>Platform</span>
            <strong>{asText(environment.platform, '—')}</strong>
          </div>
          <div className="pg-kv-cell">
            <span>GPU measured</span>
            <strong>{environment.gpu_benchmark_measured ? 'Yes' : 'No'}</strong>
          </div>
          <div className="pg-kv-cell">
            <span>vLLM module present</span>
            <strong>{environment.vllm_module_present ? 'Yes' : 'No'}</strong>
          </div>
          <div className="pg-kv-cell">
            <span>nvidia-smi present</span>
            <strong>{environment.nvidia_smi_present ? 'Yes' : 'No'}</strong>
          </div>
        </div>
        <p className="pg-muted">{asText(environment.note)}</p>
      </section>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Generic visualization for the ten NEXUS Studio tool modules
// ---------------------------------------------------------------------------

function ScalarGrid({
  data,
  title,
  limit = 24,
}: {
  data: Record<string, unknown>
  title?: string
  limit?: number
}) {
  const entries = Object.entries(data).filter(
    ([, value]) =>
      value === null ||
      ['string', 'number', 'boolean'].includes(typeof value),
  )
  if (!entries.length) return null
  return (
    <section className="pg-subsection">
      {title ? <h4>{title}</h4> : null}
      <div className="pg-kv-grid">
        {entries.slice(0, limit).map(([key, value]) => (
          <div className="pg-kv-cell" key={key}>
            <span>{humanizeKey(key)}</span>
            <strong>{valueText(value)}</strong>
          </div>
        ))}
      </div>
    </section>
  )
}

function HitList({ hits }: { hits: unknown[] }) {
  if (!hits.length) return <PgEmpty title="No hits returned." />
  return (
    <ol className="pg-hit-list">
      {hits.map((raw, index) => {
        const hit = asRecord(raw)
        return (
          <li className="pg-hit" key={`${asText(hit.chunk_id)}-${index}`}>
            <div className="pg-hit__head">
              <span className="pg-rank">#{valueText(hit.rank, String(index + 1))}</span>
              <strong>
                {asText(hit.title, asText(hit.document_title, asText(hit.document_id)))}
              </strong>
              <StudioPill tone="info">
                score {formatMetricValue(asNumber(hit.score))}
              </StudioPill>
              <StudioPill>{asText(hit.backend, 'local')}</StudioPill>
            </div>
            <p className="pg-hit__section">
              {asText(hit.section, 'Document')}
              {hit.page !== null && hit.page !== undefined
                ? ` · page ${valueText(hit.page)}`
                : ''}
            </p>
            <p className="pg-hit__snippet">
              {asText(hit.snippet, asText(hit.content))}
            </p>
          </li>
        )
      })}
    </ol>
  )
}

function TraceTable({ steps }: { steps: unknown[] }) {
  if (!steps.length) return <PgEmpty title="No trace steps recorded." />
  return (
    <div className="pg-table-scroll">
      <table className="pg-table pg-table--compact">
        <thead>
          <tr>
            <th>#</th>
            <th>Step</th>
            <th>Status</th>
            <th>Evidence</th>
            <th>Duration</th>
            <th>Summary</th>
          </tr>
        </thead>
        <tbody>
          {steps.map((raw, index) => {
            const step = asRecord(raw)
            return (
              <tr key={`${asText(step.name)}-${index}`}>
                <td>{index + 1}</td>
                <td>{asText(step.name)}</td>
                <td>{asText(step.status, 'ok')}</td>
                <td>{asText(step.evidence_kind, '—')}</td>
                <td>
                  {typeof step.duration_ms === 'number'
                    ? formatMs(step.duration_ms)
                    : '—'}
                </td>
                <td>{asText(step.summary)}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

function GenericToolVisualization({
  payload,
}: {
  payload: Record<string, unknown>
}) {
  const documents = asArray(payload.documents)
  const hits = asArray(payload.hits)
  const chunking = asRecord(payload.chunking)
  const embedding = asRecord(payload.embedding)
  const workflow = asRecord(payload.workflow)
  const classification = asRecord(payload.classification)
  const route = asRecord(payload.route)
  const decisions = asArray(payload.decisions)
  const guardrail = asRecord(payload.guardrail)
  const knowledgeHits = asArray(payload.knowledge_hits)
  const response = asText(payload.response)
  const tokens = asRecord(payload.tokens)
  const provider = asRecord(payload.provider)
  const findings = asRecord(payload.findings)
  const redaction = asRecord(payload.redaction)
  const state = asRecord(payload.state)
  const selectedTurns = asArray(payload.selected_turns)
  const toolOutput = asRecord(payload.tool_output)
  const answers = asRecord(payload.answers)
  const answerMetrics = asRecord(answers.metrics)
  const answerCases = asArray(answers.cases)
  const retrieval = asRecord(payload.retrieval)
  const retrievalMetrics = asRecord(retrieval.metrics)
  const retrievalCases = asArray(retrieval.cases)
  const recordedRun = asRecord(payload.run)
  const trace = asArray(payload.trace)
  const environment = asRecord(payload.environment)
  const storage = asRecord(payload.storage)
  const workloadProbe = asRecord(payload.workload_probe)
  const totals = asRecord(payload.totals)
  const byModel = asArray(payload.by_model)
  const failures = asArray(payload.failures)
  const chunkingComparison = asArray(
    Object.values(asRecord(payload.chunking_comparison)),
  )
  const hasToolShape = Boolean(
    response ||
      payload.tool_output !== undefined ||
      payload.tool_output === null && 'selected_tool' in payload ||
      payload.allowed !== undefined ||
      payload.state !== undefined ||
      payload.answers !== undefined ||
      payload.run !== undefined ||
      payload.environment !== undefined ||
      payload.by_model !== undefined ||
      payload.test_output !== undefined,
  )

  return (
    <div className="pg-viz">
      <div className="pg-tile-grid">
        {payload.synthetic === true ? (
          <Tile
            label="Input source"
            value="Synthetic sample"
            evidence="simulated"
            hint={asText(payload.input_source, 'builtin_sample')}
          />
        ) : 'input_source' in payload ? (
          <Tile
            label="Input source"
            value={asText(payload.input_source, 'user')}
            evidence="actual"
          />
        ) : null}
        {documents.length ? (
          <Tile
            label="Documents"
            value={formatMetricValue(documents.length)}
            evidence="actual"
            hint={documents
              .map((raw) => asText(asRecord(raw).title || asRecord(raw).filename))
              .slice(0, 3)
              .join(', ')}
          />
        ) : null}
        {hits.length ? (
          <Tile
            label="Retrieved hits"
            value={formatMetricValue(hits.length)}
            evidence="actual"
            hint={
              embedding.model
                ? `${asText(embedding.model)} · ${formatMetricValue(asNumber(embedding.dimensions))} dims`
                : undefined
            }
          />
        ) : null}
        {'chunk_count' in chunking ? (
          <Tile
            label="Chunks"
            value={formatMetricValue(asNumber(chunking.chunk_count))}
            evidence="actual"
            hint={`${asText(chunking.strategy)} · ${formatMetricValue(asNumber(chunking.chunk_size))}/${formatMetricValue(asNumber(chunking.chunk_overlap))}`}
          />
        ) : null}
        {response ? (
          <>
            <Tile
              label="Provider"
              value={asText(provider.model, asText(payload.effective_backend))}
              evidence="actual"
              hint={asText(provider.label)}
            />
            <Tile
              label="Output tokens"
              value={formatMetricValue(asNumber(tokens.output))}
              evidence="actual"
            />
          </>
        ) : null}
        {payload.allowed !== undefined ? (
          <>
            <Tile
              label="Guardrail decision"
              value={payload.allowed ? 'Allowed' : 'Blocked'}
              evidence="actual"
              hint={`risk ${asText(payload.risk, 'none')}`}
            />
            <Tile
              label="Findings"
              value={formatMetricValue(
                asArray(findings.prompt_injection).length +
                  asArray(findings.unsafe_content).length +
                  asArray(findings.pii).length,
              )}
              evidence="actual"
            />
          </>
        ) : null}
        {payload.state !== undefined ? (
          <>
            <Tile
              label="Stored turns"
              value={formatMetricValue(asNumber(state.turn_count))}
              evidence="actual"
              hint={`session ${asText(payload.session_id)}`}
            />
            <Tile
              label="Selected turns"
              value={formatMetricValue(selectedTurns.length)}
              evidence="actual"
              hint={`${formatMetricValue(asNumber(payload.dropped_turns))} dropped`}
            />
          </>
        ) : null}
        {payload.answers !== undefined ? (
          <>
            <Tile
              label="Faithfulness"
              value={formatMetricValue(asNumber(answerMetrics.faithfulness))}
              evidence="actual"
            />
            <Tile
              label="Relevance"
              value={formatMetricValue(asNumber(answerMetrics.relevance))}
              evidence="actual"
            />
            <Tile
              label="Expected coverage"
              value={formatMetricValue(asNumber(answerMetrics.expected_coverage))}
              evidence="actual"
            />
          </>
        ) : null}
        {payload.run !== undefined ? (
          <>
            <Tile
              label="Replayed run"
              value={asText(recordedRun.lab_id, '—')}
              evidence="actual"
              hint={asText(recordedRun.id)}
            />
            <Tile
              label="Status"
              value={asText(recordedRun.status, '—')}
              evidence="actual"
              hint={`${trace.length} step(s)`}
            />
          </>
        ) : null}
        {payload.environment !== undefined ? (
          <>
            <Tile
              label="Python"
              value={asText(environment.python_version, '—')}
              evidence="actual"
              hint={`${formatMetricValue(asNumber(environment.cpu_count))} CPU(s)`}
            />
            <Tile
              label="Storage"
              value={storage.available ? 'Available' : 'Unavailable'}
              evidence="actual"
              hint={`${formatMetricValue(asNumber(storage.documents))} doc(s) · ${formatMetricValue(asNumber(storage.runs))} run(s)`}
            />
            <Tile
              label="Probe"
              value={formatMetricValue(asNumber(workloadProbe.duration_ms))}
              unit="ms"
              evidence="actual"
              hint={`${formatMetricValue(asNumber(workloadProbe.iterations_per_second))} iter/s`}
            />
          </>
        ) : null}
        {payload.by_model !== undefined ? (
          <>
            <Tile
              label="Requests"
              value={formatMetricValue(asNumber(totals.requests))}
              evidence="actual"
            />
            <Tile
              label="Total tokens"
              value={formatMetricValue(asNumber(totals.total_tokens))}
              evidence="actual"
            />
            <Tile
              label="Estimated cost"
              value={`$${formatMetricValue(asNumber(totals.estimated_cost_usd), '')}`}
              evidence="estimated"
              hint={`p95 ${formatMetricValue(asNumber(totals.p95_latency_ms))} ms`}
            />
          </>
        ) : null}
        {payload.tool_output !== undefined ? (
          <>
            <Tile
              label="Selected tool"
              value={asText(payload.selected_tool, '—')}
              evidence="actual"
            />
            <Tile
              label="Executed"
              value={payload.error ? 'Failed' : 'Succeeded'}
              evidence="actual"
              hint={asText(payload.description)}
            />
          </>
        ) : null}
      </div>

      {payload.error ? (
        <section className="pg-subsection">
          <h4>Tool error</h4>
          <PgEmpty title={asText(payload.error)} />
        </section>
      ) : null}

      {documents.length ? (
        <section className="pg-subsection">
          <h4>Documents used</h4>
          <div className="pg-badge-row">
            {documents.map((raw, index) => {
              const doc = asRecord(raw)
              return (
                <StudioPill key={`${asText(doc.id)}-${index}`}>
                  {asText(doc.title, asText(doc.filename))}
                  {doc.synthetic ? ' · synthetic' : ''}
                </StudioPill>
              )
            })}
          </div>
        </section>
      ) : null}

      {hits.length ? (
        <section className="pg-subsection">
          <h4>Retrieved chunks and scores</h4>
          <p className="pg-query">{asText(payload.query)}</p>
          <HitList hits={hits} />
        </section>
      ) : null}

      {chunkingComparison.length ? (
        <section className="pg-subsection">
          <h4>Chunking comparison</h4>
          <div className="pg-table-scroll">
            <table className="pg-table pg-table--compact">
              <thead>
                <tr>
                  <th>Strategy</th>
                  <th>Chunks</th>
                  <th>Avg chars</th>
                  <th>Duration</th>
                </tr>
              </thead>
              <tbody>
                {chunkingComparison.map((raw, index) => {
                  const row = asRecord(raw)
                  return (
                    <tr key={index}>
                      <td>{asText(row.strategy)}</td>
                      <td>{formatMetricValue(asNumber(row.chunk_count))}</td>
                      <td>{formatMetricValue(asNumber(row.avg_chunk_chars))}</td>
                      <td>{formatMs(asNumber(row.duration_ms))}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}

      {asArray(chunking.previews).length ? (
        <section className="pg-subsection">
          <h4>Chunk previews</h4>
          {asArray(chunking.previews).map((raw, index) => {
            const chunk = asRecord(raw)
            return (
              <article className="pg-doc-chunk" key={index}>
                <header>
                  <strong>#{asText(chunk.ordinal, String(index + 1))}</strong>
                  <StudioPill>{asText(chunk.section, 'Document')}</StudioPill>
                  <span className="pg-muted">
                    {formatMetricValue(asNumber(chunk.char_count))} chars
                  </span>
                </header>
                <p>{asText(chunk.content)}</p>
              </article>
            )
          })}
        </section>
      ) : null}

      {response ? (
        <section className="pg-subsection">
          <h4>Response</h4>
          <div className="pg-text-box">
            <pre>{response}</pre>
          </div>
          {provider.fallback_reason ? (
            <p className="pg-muted">
              Fallback: {asText(provider.fallback_reason)}
            </p>
          ) : null}
        </section>
      ) : null}

      {Object.keys(workflow).length ? (
        <>
          <section className="pg-subsection">
            <h4>Workflow</h4>
            <div className="pg-badge-row">
              <StudioPill tone="info">
                {asText(payload.pattern, 'workflow')}
              </StudioPill>
              <StudioPill>category {asText(classification.category)}</StudioPill>
              <StudioPill>specialist {asText(route.specialist)}</StudioPill>
            </div>
            <p className="pg-muted">
              {asText(classification.reason)}
            </p>
            <div className="pg-chip-row">
              {asArray(workflow.executed_nodes).map((node, index) => (
                <span className="pg-mini-chip" key={`${asText(node)}-${index}`}>
                  {index + 1}. {asText(node)}
                </span>
              ))}
            </div>
          </section>
          {decisions.length ? (
            <section className="pg-subsection">
              <h4>Routing decisions</h4>
              <div className="pg-table-scroll">
                <table className="pg-table pg-table--compact">
                  <thead>
                    <tr>
                      <th>Node</th>
                      <th>Decision</th>
                      <th>Reason</th>
                    </tr>
                  </thead>
                  <tbody>
                    {decisions.map((raw, index) => {
                      const decision = asRecord(raw)
                      return (
                        <tr key={index}>
                          <td>{asText(decision.node)}</td>
                          <td>{asText(decision.decision)}</td>
                          <td>{asText(decision.reason)}</td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            </section>
          ) : null}
          <section className="pg-subsection">
            <h4>Final draft</h4>
            <div className="pg-text-box">
              <pre>{asText(payload.final, asText(payload.draft))}</pre>
            </div>
          </section>
        </>
      ) : null}

      {knowledgeHits.length ? (
        <section className="pg-subsection">
          <h4>Knowledge hits</h4>
          <HitList hits={knowledgeHits} />
        </section>
      ) : null}

      {Object.keys(guardrail).length ? (
        <ScalarGrid data={guardrail} title="Guardrail" />
      ) : null}

      {payload.allowed !== undefined ? (
        <section className="pg-subsection">
          <h4>Findings and safe text</h4>
          <div className="pg-badge-row">
            <StudioPill tone={payload.allowed ? 'ok' : 'danger'}>
              {payload.allowed ? 'allowed' : 'blocked'}
            </StudioPill>
            <StudioPill tone="warn">risk {asText(payload.risk, 'none')}</StudioPill>
            {asArray(findings.pii).map((item, index) => (
              <StudioPill key={`pii-${index}`} tone="warn">
                pii: {asText(item)}
              </StudioPill>
            ))}
            {asArray(findings.prompt_injection).map((item, index) => (
              <StudioPill key={`inj-${index}`} tone="danger">
                injection: {asText(item)}
              </StudioPill>
            ))}
            {asArray(findings.unsafe_content).map((item, index) => (
              <StudioPill key={`unsafe-${index}`} tone="danger">
                unsafe: {asText(item)}
              </StudioPill>
            ))}
          </div>
          {redaction.applied ? (
            <>
              <h4>Redacted text</h4>
              <div className="pg-text-box">
                <pre>{asText(redaction.redacted_text)}</pre>
              </div>
            </>
          ) : null}
          {asArray(payload.structured_reasons).length ? (
            <ul className="pg-list">
              {asArray(payload.structured_reasons).map((raw, index) => {
                const item = asRecord(raw)
                return (
                  <li key={index}>
                    {asText(item.type)}: {asText(item.name)}
                  </li>
                )
              })}
            </ul>
          ) : null}
        </section>
      ) : null}

      {payload.state !== undefined ? (
        <section className="pg-subsection">
          <h4>Saved conversation state</h4>
          <ScalarGrid data={state} />
          <h4>Assembled context</h4>
          <div className="pg-text-box">
            <pre>{asText(payload.context, '(empty)')}</pre>
          </div>
          {selectedTurns.length ? (
            <ol className="pg-memory-list">
              {selectedTurns.map((raw, index) => {
                const turn = asRecord(raw)
                return (
                  <li key={index}>
                    <div className="pg-memory-item__head">
                      <StudioPill tone={turn.role === 'assistant' ? 'info' : 'muted'}>
                        {asText(turn.role, 'turn')}
                      </StudioPill>
                      <span className="pg-muted">
                        {formatMetricValue(asNumber(turn.tokens))} token(s)
                      </span>
                    </div>
                    <p>{asText(turn.content)}</p>
                  </li>
                )
              })}
            </ol>
          ) : null}
        </section>
      ) : null}

      {payload.tool_output !== undefined ? (
        <section className="pg-subsection">
          <h4>Tool output</h4>
          <ScalarGrid data={toolOutput} />
          <JsonBlock value={toolOutput} label="Raw tool output" />
        </section>
      ) : null}

      {payload.answers !== undefined || payload.retrieval !== undefined ? (
        <>
          {payload.answers !== undefined ? (
            <section className="pg-subsection">
              <h4>Answer quality</h4>
              <ScalarGrid data={answerMetrics} />
              {answerCases.length ? (
                <div className="pg-table-scroll">
                  <table className="pg-table pg-table--compact">
                    <thead>
                      <tr>
                        <th>#</th>
                        <th>Question</th>
                        <th>Faithfulness</th>
                        <th>Relevance</th>
                        <th>Coverage</th>
                        <th>Result</th>
                      </tr>
                    </thead>
                    <tbody>
                      {answerCases.map((raw, index) => {
                        const row = asRecord(raw)
                        return (
                          <tr key={index}>
                            <td>{valueText(row.index, String(index + 1))}</td>
                            <td>{asText(row.question)}</td>
                            <td>{formatMetricValue(asNumber(row.faithfulness))}</td>
                            <td>{formatMetricValue(asNumber(row.relevance))}</td>
                            <td>
                              {formatMetricValue(asNumber(row.expected_coverage))}
                            </td>
                            <td>
                              <StudioPill tone={row.passed ? 'ok' : 'warn'}>
                                {row.passed ? 'Passed' : 'Needs work'}
                              </StudioPill>
                              {asArray(row.failure_reasons).length ? (
                                <small className="pg-cell-sub">
                                  {asArray(row.failure_reasons)
                                    .map((item) => asText(item))
                                    .join(', ')}
                                </small>
                              ) : null}
                            </td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                </div>
              ) : null}
            </section>
          ) : null}
          {Object.keys(retrievalMetrics).length ? (
            <section className="pg-subsection">
              <h4>Retrieval quality</h4>
              <ScalarGrid data={retrievalMetrics} />
              {retrievalCases.length ? (
                <div className="pg-table-scroll">
                  <table className="pg-table pg-table--compact">
                    <thead>
                      <tr>
                        <th>#</th>
                        <th>Question</th>
                        <th>Found terms</th>
                        <th>Missing terms</th>
                        <th>First rank</th>
                      </tr>
                    </thead>
                    <tbody>
                      {retrievalCases.map((raw, index) => {
                        const row = asRecord(raw)
                        return (
                          <tr key={index}>
                            <td>{valueText(row.index, String(index + 1))}</td>
                            <td>{asText(row.question)}</td>
                            <td>
                              {asArray(row.found_terms)
                                .map((item) => asText(item))
                                .join(', ') || '—'}
                            </td>
                            <td>
                              {asArray(row.missing_terms)
                                .map((item) => asText(item))
                                .join(', ') || '—'}
                            </td>
                            <td>{valueText(row.first_relevant_rank)}</td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                </div>
              ) : null}
            </section>
          ) : null}
        </>
      ) : null}

      {payload.run !== undefined ? (
        <section className="pg-subsection">
          <h4>Replayed execution trace</h4>
          <ScalarGrid data={recordedRun} />
          <TraceTable steps={trace} />
        </section>
      ) : null}

      {payload.environment !== undefined ? (
        <>
          <ScalarGrid data={environment} title="Environment" />
          <ScalarGrid data={storage} title="Storage" />
          <ScalarGrid data={workloadProbe} title="Workload probe" />
        </>
      ) : null}

      {payload.by_model !== undefined ? (
        <section className="pg-subsection">
          <h4>By model</h4>
          <div className="pg-table-scroll">
            <table className="pg-table pg-table--compact">
              <thead>
                <tr>
                  <th>Model</th>
                  <th>Requests</th>
                  <th>Tokens</th>
                  <th>Avg latency</th>
                  <th>p95</th>
                  <th>Est. cost</th>
                  <th>Pricing</th>
                </tr>
              </thead>
              <tbody>
                {byModel.map((raw, index) => {
                  const row = asRecord(raw)
                  return (
                    <tr key={index}>
                      <td>{asText(row.model)}</td>
                      <td>{formatMetricValue(asNumber(row.requests))}</td>
                      <td>{formatMetricValue(asNumber(row.total_tokens))}</td>
                      <td>
                        {formatMetricValue(asNumber(row.avg_latency_ms), 'ms')}
                      </td>
                      <td>{formatMetricValue(asNumber(row.p95_latency_ms), 'ms')}</td>
                      <td>${formatMetricValue(asNumber(row.cost_usd), '')}</td>
                      <td>
                        {asArray(row.pricing_sources)
                          .map((item) => asText(item))
                          .join(', ')}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}

      {failures.length ? (
        <section className="pg-subsection">
          <h4>Failures and warnings</h4>
          <ul className="pg-list">
            {failures.map((raw, index) => (
              <li key={index}>
                {typeof raw === 'string' ? raw : valueText(raw)}
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      {!hasToolShape &&
      !documents.length &&
      !hits.length &&
      !Object.keys(workflow).length &&
      !response ? (
        <JsonBlock value={payload} label="Result payload" />
      ) : null}
    </div>
  )
}

export default function LabVisualization({
  labId,
  result,
}: {
  labId: string
  result: PlaygroundResult
}) {
  const payload = asRecord(result.result)
  if (labId === 'llm-internals') {
    return <LlmInternalsVisualization payload={payload} />
  }
  if (labId === 'rag-engineering') {
    return <RagEngineeringVisualization payload={payload} />
  }
  if (labId === 'agent-engineering') {
    return <AgentEngineeringVisualization payload={payload} />
  }
  if (labId === 'evaluation-optimization') {
    return <EvaluationOptimizationVisualization payload={payload} />
  }
  if (labId === 'memory-knowledge') {
    return <MemoryKnowledgeVisualization payload={payload} />
  }
  if (labId === 'infrastructure-performance') {
    return <InfrastructurePerformanceVisualization payload={payload} />
  }
  return <GenericToolVisualization payload={payload} />
}

export function VisualizationMeta({ result }: { result: PlaygroundResult }) {
  return (
    <div className="pg-viz-meta">
      <span className="pg-muted">
        Generated {formatDateTime(result.generated_at)} ·{' '}
        {formatMs(result.duration_ms)}
      </span>
      <div className="pg-badge-row">
        {result.evidence_kinds.map((kind) => (
          <EvidencePill key={kind} kind={kind} />
        ))}
      </div>
    </div>
  )
}
