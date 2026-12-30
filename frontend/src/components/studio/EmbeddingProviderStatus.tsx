import type { StudioEmbeddingProvider } from '../../api/studio'
import { providerAvailabilityLabel } from '../../lib/embeddingAvailability'

export function ProviderAvailabilityList({
  providers,
}: {
  providers: StudioEmbeddingProvider[]
}) {
  if (!providers.length) return null
  return (
    <div
      className="embed-provider-status"
      role="status"
      aria-label="Embedding provider availability"
    >
      {providers.map((provider) => (
        <article
          className="embed-provider-status__item"
          key={provider.provider}
        >
          <header className="embed-provider-status__head">
            <strong>{provider.provider_label}</strong>
            <span
              className={
                provider.available
                  ? 'embed-provider-status__state embed-provider-status__state--ready'
                  : 'embed-provider-status__state'
              }
            >
              {providerAvailabilityLabel(provider)}
            </span>
          </header>
          {provider.reason ? (
            <p className="embed-provider-status__reason">{provider.reason}</p>
          ) : null}
          {provider.setup ? (
            <p className="embed-provider-status__setup">{provider.setup}</p>
          ) : null}
        </article>
      ))}
    </div>
  )
}

