import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import type { PlaygroundRerankStrategyInfo } from '../../api/playground'
import { DEFAULT_RERANK_STRATEGIES } from '../../lib/rerankStrategies'
import RerankStrategyExplainer from './RerankStrategyExplainer'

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

function strategy(
  id: string,
  overrides: Partial<PlaygroundRerankStrategyInfo> = {},
): PlaygroundRerankStrategyInfo {
  return {
    ...DEFAULT_RERANK_STRATEGIES.find((item) => item.id === id)!,
    ...overrides,
  }
}

describe('RerankStrategyExplainer', () => {
  it('explains Lexical Reranking as ready without external models', () => {
    const visible = visibleText(
      renderToStaticMarkup(
        createElement(RerankStrategyExplainer, {
          strategy: strategy('lexical'),
        }),
      ),
    )
    expect(visible).toContain('Lexical Reranking')
    expect(visible).toContain('Ready')
    expect(visible).toContain(
      'Uses keyword and text overlap to estimate query-document relevance.',
    )
    expect(visible).toContain(
      'Compares query terms with document content and related metadata, then calculates a relevance score.',
    )
    expect(visible).toContain('No external model required.')
    expect(visible).toContain('Fast, lightweight reranking.')
    expect(visible).not.toContain('Setup needed')
    expect(visible).not.toContain('Missing:')
  })

  it('shows missing setup for an unavailable Cross-Encoder', () => {
    const visible = visibleText(
      renderToStaticMarkup(
        createElement(RerankStrategyExplainer, {
          strategy: strategy('cross_encoder', {
            available: false,
            status: 'Not configured',
            missing: [
              "No neural cross-encoder backend is installed; install the optional 'sentence-transformers' package.",
            ],
            setup_instructions: [
              "Install the optional dependency: pip install '.[rerank]' (installs sentence-transformers).",
              'Cross-Encoder model: cross-encoder/ms-marco-MiniLM-L-6-v2.',
            ],
          }),
        }),
      ),
    )
    expect(visible).toContain('Cross-Encoder Reranking')
    expect(visible).toContain('Not configured')
    expect(visible).toContain(
      'Uses a neural model to evaluate the query and each document together.',
    )
    expect(visible).toContain(
      "Scores each query-document pair and orders documents based on the model's relevance scores.",
    )
    expect(visible).toContain('Configured Cross-Encoder model and required dependencies.')
    expect(visible).toContain('More semantic relevance evaluation.')
    expect(visible).toContain('Missing:')
    expect(visible).toContain("pip install '.[rerank]'")
    expect(visible).not.toContain('Traceback')
  })

  it('explains LLM Reranking and lists credentials when unavailable', () => {
    const visible = visibleText(
      renderToStaticMarkup(
        createElement(RerankStrategyExplainer, {
          strategy: strategy('llm', {
            available: false,
            status: 'Not configured',
            missing: [
              "Provider model 'gemini-3.1-flash-lite' is not available in the configured provider registry.",
              'GEMINI_API_KEY is not set.',
              'ALLOW_LIVE_PROVIDER_CALLS=1 is required for live LLM calls.',
            ],
            setup_instructions: [
              'Provider: gemini; model: gemini-3.1-flash-lite.',
              'Set GEMINI_API_KEY in .env using a Google AI Studio API key.',
              'Set ALLOW_LIVE_PROVIDER_CALLS=1 in .env to allow live LLM calls.',
            ],
          }),
        }),
      ),
    )
    expect(visible).toContain('LLM Reranking')
    expect(visible).toContain('Not configured')
    expect(visible).toContain(
      'Uses an LLM to assess and reorder retrieved documents.',
    )
    expect(visible).toContain(
      'Provides the query and retrieved candidates to the LLM and obtains a relevance-based ordering.',
    )
    expect(visible).toContain('Configured LLM provider, API credentials and model.')
    expect(visible).toContain('Flexible relevance evaluation using language understanding.')
    expect(visible).toContain('GEMINI_API_KEY')
    expect(visible).toContain('ALLOW_LIVE_PROVIDER_CALLS=1')
    expect(visible).toContain('gemini-3.1-flash-lite')
  })

  it('shows Ready and hides setup details when a neural strategy is configured', () => {
    const visible = visibleText(
      renderToStaticMarkup(
        createElement(RerankStrategyExplainer, {
          strategy: strategy('cross_encoder', {
            available: true,
            status: 'Ready',
            missing: [],
            setup_instructions: [],
          }),
        }),
      ),
    )
    expect(visible).toContain('Cross-Encoder Reranking')
    expect(visible).toContain('Ready')
    expect(visible).not.toContain('Not configured')
    expect(visible).not.toContain('Missing:')
  })
})
