import type { StudioEmbeddingProvider } from '../api/studio'

export function providerAvailabilityLabel(
  provider: StudioEmbeddingProvider,
): string {
  if (provider.available) return 'Ready'
  if (provider.auth_failed || provider.error_code === 'authentication_failed') {
    return 'Authentication failed'
  }
  if (provider.error_code === 'credentials_missing') return 'Credentials missing'
  if (provider.error_code === 'live_calls_disabled') return 'Live calls disabled'
  if (
    provider.configured === true &&
    provider.live_allowed === false &&
    provider.provider === 'gemini'
  ) {
    return 'Live calls disabled'
  }
  if (provider.error_code === 'dependency_missing') return 'Dependency missing'
  if (provider.error_code === 'model_unavailable') return 'No usable model'
  if (provider.error_code === 'rate_limited') return 'Rate limited'
  if (provider.error_code === 'provider_unavailable') return 'Unavailable'
  if (provider.reachable === false) return 'Unavailable'
  return 'Not configured'
}

