import type { PlaygroundRerankStrategyInfo } from '../../api/playground'

export default function RerankStrategyExplainer({
  strategy,
  loading = false,
}: {
  strategy: PlaygroundRerankStrategyInfo
  loading?: boolean
}) {
  const hasSetupDetails =
    strategy.missing.length > 0 || strategy.setup_instructions.length > 0
  return (
    <section
      className="rerank-engineering__strategy-info"
      aria-live="polite"
      aria-label={`${strategy.label} details`}
    >
      <div className="rerank-engineering__strategy-head">
        <strong>{strategy.label}</strong>
        <span
          className={
            strategy.available
              ? 'rerank-engineering__availability rerank-engineering__availability--ready'
              : 'rerank-engineering__availability rerank-engineering__availability--unavailable'
          }
        >
          {strategy.available ? 'Ready' : 'Not configured'}
        </span>
      </div>
      <p className="rerank-engineering__strategy-description">
        {strategy.description}
      </p>
      <dl className="rerank-engineering__strategy-facts">
        <div>
          <dt>How it works</dt>
          <dd>{strategy.how_it_works}</dd>
        </div>
        <div>
          <dt>Requirement</dt>
          <dd>{strategy.requirement}</dd>
        </div>
        <div>
          <dt>Best for</dt>
          <dd>{strategy.best_for}</dd>
        </div>
      </dl>
      {!strategy.available ? (
        hasSetupDetails ? (
          <div className="rerank-engineering__strategy-setup" role="alert">
            {strategy.missing.length ? (
              <>
                <strong>Missing:</strong>
                <ul>
                  {strategy.missing.map((item, index) => (
                    <li key={`missing-${index}`}>{item}</li>
                  ))}
                </ul>
              </>
            ) : null}
            {strategy.setup_instructions.length ? (
              <>
                <strong>How to configure:</strong>
                <ul>
                  {strategy.setup_instructions.map((item, index) => (
                    <li key={`setup-${index}`}>{item}</li>
                  ))}
                </ul>
              </>
            ) : null}
          </div>
        ) : loading ? (
          <p className="rerank-engineering__status" role="status">
            <span className="spinner" aria-hidden="true" />
            Checking configuration…
          </p>
        ) : null
      ) : null}
    </section>
  )
}
