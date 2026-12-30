import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import type { StudioEmbeddingProvider } from '../../api/studio'
import {
  ProviderAvailabilityList,
} from './EmbeddingProviderStatus'
import { providerAvailabilityLabel } from '../../lib/embeddingAvailability'

function provider(
  overrides: Partial<StudioEmbeddingProvider> = {},
): StudioEmbeddingProvider {
  return {
    provider: 'gemini',
    provider_label: 'Google Gemini',
    local: false,
    configured: true,
    live_allowed: true,
    reachable: true,
    available: true,
    reason: '',
    setup: 'Get an API key from Google AI Studio and set it in the server environment.',
    models: [],
    ...overrides,
  }
}

function visibleText(html: string): string {
  return html
    .replace(/<[^>]+>/g, ' ')
    .replace(/&amp;/g, '&')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"')
    .replace(/&#x27;|&#39;/g, "'")
    .replace(/\s+/g, ' ')
    .trim()
}

describe('providerAvailabilityLabel', () => {
  it('distinguishes ready, missing credentials, authentication failure, disabled live calls, missing dependency, and unavailable models', () => {
    expect(providerAvailabilityLabel(provider())).toBe('Ready')
    expect(
      providerAvailabilityLabel(
        provider({ available: false, error_code: 'credentials_missing' }),
      ),
    ).toBe('Credentials missing')
    expect(
      providerAvailabilityLabel(
        provider({
          available: false,
          auth_failed: true,
          error_code: 'authentication_failed',
        }),
      ),
    ).toBe('Authentication failed')
    expect(
      providerAvailabilityLabel(
        provider({ available: false, error_code: 'live_calls_disabled' }),
      ),
    ).toBe('Live calls disabled')
    expect(
      providerAvailabilityLabel(
        provider({ available: false, error_code: 'dependency_missing' }),
      ),
    ).toBe('Dependency missing')
    expect(
      providerAvailabilityLabel(
        provider({ available: false, error_code: 'model_unavailable' }),
      ),
    ).toBe('No usable model')
    expect(
      providerAvailabilityLabel(
        provider({ available: false, error_code: 'provider_unavailable' }),
      ),
    ).toBe('Unavailable')
  })
})

describe('ProviderAvailabilityList', () => {
  it('renders provider-specific status, reason, and setup instructions', () => {
    const html = renderToStaticMarkup(
      createElement(ProviderAvailabilityList, {
        providers: [
          provider({
            available: false,
            reachable: false,
            auth_failed: true,
            error_code: 'authentication_failed',
            reason:
              'Google Gemini authentication failed (HTTP 401). The configured credential is invalid, expired, or is not a Google AI Studio API key.',
            setup:
              'Get an API key from Google AI Studio, set it in the server environment, enable live provider calls, then refresh models.',
          }),
          provider({
            provider: 'ollama',
            provider_label: 'Ollama (local)',
            available: false,
            reachable: false,
            error_code: 'provider_unavailable',
            reason: 'Local Ollama is not reachable right now (URLError).',
            setup: 'Start Ollama on this machine, then refresh models.',
          }),
        ],
      }),
    )
    const visible = visibleText(html)
    expect(visible).toContain('Google Gemini')
    expect(visible).toContain('Authentication failed')
    expect(visible).toContain('Google Gemini authentication failed (HTTP 401).')
    expect(visible).toContain('Get an API key from Google AI Studio')
    expect(visible).toContain('Ollama (local)')
    expect(visible).toContain('Unavailable')
    expect(visible).toContain('Local Ollama is not reachable right now (URLError).')
    expect(visible).toContain('Start Ollama on this machine, then refresh models.')
  })

  it('renders a ready provider badge', () => {
    const visible = visibleText(
      renderToStaticMarkup(
        createElement(ProviderAvailabilityList, {
          providers: [provider()],
        }),
      ),
    )
    expect(visible).toContain('Google Gemini')
    expect(visible).toContain('Ready')
  })
})
