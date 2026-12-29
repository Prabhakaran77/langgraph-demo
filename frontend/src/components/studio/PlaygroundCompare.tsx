import type { PlaygroundComparison } from '../../api/playground'
import { formatDateTime, formatMs, humanizeKey, valueText } from '../../lib/studio'
import { StudioPill } from './StudioUi'
import { formatDelta, formatMetricValue } from '../../lib/playground'
import { EvidencePill, PgEmpty, RunStatusPill } from './PlaygroundUi'

function ItemLabel({ item }: { item: PlaygroundComparison['items'][number] }) {
  return (
    <span className="pg-compare-item-label">
      <strong>{item.name || item.id}</strong>
      <small>
        {item.lab_label || item.lab_id}
        {item.experiment_id ? ` · experiment ${item.experiment_id}` : ''}
      </small>
    </span>
  )
}

export function ComparisonPanel({
  comparison,
}: {
  comparison: PlaygroundComparison
}) {
  const items = comparison.items
  const metricRows = comparison.metrics
  const changedConfig = comparison.config.differences
  return (
    <div className="pg-compare">
      <div className="pg-compare__head">
        <div>
          <div className="pg-badge-row">
            <StudioPill tone={comparison.same_lab ? 'info' : 'warn'}>
              {comparison.same_lab ? 'Same lab' : 'Cross-lab comparison'}
            </StudioPill>
            <StudioPill tone={comparison.comparable ? 'ok' : 'warn'}>
              {comparison.comparable ? 'Comparable' : 'Not fully comparable'}
            </StudioPill>
            {comparison.labs.map((lab) => (
              <StudioPill key={lab}>{lab}</StudioPill>
            ))}
          </div>
          <p className="pg-compare__summary">{comparison.summary}</p>
          {comparison.note ? (
            <p className="pg-muted">{comparison.note}</p>
          ) : null}
        </div>
        <span className="pg-muted pg-nowrap">
          {formatDateTime(comparison.generated_at)}
        </span>
      </div>

      <div className="pg-table-scroll">
        <table className="pg-table">
          <thead>
            <tr>
              <th>Item</th>
              <th>Status</th>
              <th>Primary metric</th>
              <th>Evidence</th>
              <th>Evaluation</th>
              <th>Duration</th>
            </tr>
          </thead>
          <tbody>
            {items.map((item) => (
              <tr key={item.id}>
                <td>
                  <ItemLabel item={item} />
                </td>
                <td>
                  <RunStatusPill status={item.status} />
                </td>
                <td>
                  {item.primary_metric &&
                  item.primary_metric.value !== undefined ? (
                    <>
                      <strong>
                        {formatMetricValue(
                          item.primary_metric.value,
                          item.primary_metric.unit || '',
                        )}
                      </strong>
                      <small className="pg-cell-sub">
                        {item.primary_metric.label ||
                          humanizeKey(item.primary_metric.key || '')}
                      </small>
                    </>
                  ) : (
                    '—'
                  )}
                </td>
                <td>
                  <div className="pg-badge-row">
                    {item.evidence_kinds.length ? (
                      item.evidence_kinds.map((kind) => (
                        <EvidencePill key={kind} kind={kind} />
                      ))
                    ) : (
                      <span className="pg-muted">—</span>
                    )}
                  </div>
                </td>
                <td>
                  {item.evaluation ? (
                    <span className="pg-inline">
                      <StudioPill
                        tone={item.evaluation.passed ? 'ok' : 'danger'}
                      >
                        {item.evaluation.passed ? 'Passed' : 'Failed'}
                      </StudioPill>
                      {typeof item.evaluation.score === 'number' ? (
                        <span>{item.evaluation.score.toFixed(3)}</span>
                      ) : null}
                    </span>
                  ) : (
                    '—'
                  )}
                </td>
                <td>{formatMs(item.duration_ms)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="pg-compare__grid">
        <section className="pg-subsection">
          <h4>Metric comparison</h4>
          {metricRows.length ? (
            <div className="pg-table-scroll">
              <table className="pg-table pg-table--compact">
                <thead>
                  <tr>
                    <th>Metric</th>
                    {items.map((item) => (
                      <th key={item.id}>{item.name || item.id}</th>
                    ))}
                    <th>Delta</th>
                  </tr>
                </thead>
                <tbody>
                  {metricRows.map((row) => (
                    <tr
                      key={row.key}
                      className={row.changed ? 'pg-row--changed' : undefined}
                    >
                      <td>{humanizeKey(row.key)}</td>
                      {items.map((item) => (
                        <td key={item.id}>
                          {formatMetricValue(row.values[item.id])}
                        </td>
                      ))}
                      <td>
                        {typeof row.delta === 'number'
                          ? formatDelta(row.delta)
                          : '—'}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <PgEmpty title="No metrics returned for this comparison." />
          )}
        </section>

        <section className="pg-subsection">
          <h4>Configuration differences</h4>
          {changedConfig.length ? (
            <div className="pg-table-scroll">
              <table className="pg-table pg-table--compact">
                <thead>
                  <tr>
                    <th>Config field</th>
                    {items.map((item) => (
                      <th key={item.id}>{item.name || item.id}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {changedConfig.map((row) => (
                    <tr key={row.key}>
                      <td>{humanizeKey(row.key)}</td>
                      {items.map((item) => (
                        <td key={item.id}>
                          <code className="pg-code-inline">
                            {valueText(row.values[item.id])}
                          </code>
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <PgEmpty title="Configurations are identical." />
          )}
        </section>
      </div>
    </div>
  )
}
