import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import type {
  StudioRetrievalResponse,
  StudioUploadDocument,
} from '../../api/studio'
import RerankDemo, { RerankComparison } from './RerankDemo'

function visibleText(html: string): string {
  return html
    .replace(/<[^>]+>/g, ' ')
    .replace(/&amp;/g, '&')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"')
    .replace(/&#x27;|&#39;/g, "'")
    .replace(/&nbsp;/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
}

const DOCUMENT: StudioUploadDocument = {
  id: 'upload-doc-1',
  document_id: 'upload-doc-1',
  filename: 'product-guide.md',
  title: 'Product Guide',
  source_type: 'markdown',
  version: 'v1',
  tenant_id: 'demo',
  acl_tags: ['employee'],
  tags: [],
  synthetic: false,
  language: 'en',
  checksum: 'checksum',
  size_bytes: 1024,
  uploaded_at: '2026-12-30T00:00:00Z',
  block_count: 2,
  chunk_count: 3,
  token_estimate: 100,
}

function retrievalResult(
  overrides: Partial<StudioRetrievalResponse> = {},
): StudioRetrievalResponse {
  return {
    available: true,
    source: 'uploads',
    technique: 'rerank',
    query: 'billing settings',
    backend: 'reranked',
    policy_version: 'p0-2.1',
    hits: [],
    rerank: {
      enabled: true,
      strategy: 'lexical',
      reranker: 'lexical',
      model: 'lexical-overlap-v1',
      model_name: 'lexical-overlap-v1',
      retrieval_top_k: 5,
      rerank_top_n: 5,
      candidate_k: 5,
      candidate_count: 2,
      output_count: 2,
      source_backend: 'uploads-bm25',
      fallback_used: false,
      fallback_reason: '',
      proxy: false,
      reordered: true,
      dropped_unauthorized: 0,
      rejected_outputs: 0,
      latency_ms: 1.1,
      before: [
        {
          chunk_id: 'chk_1',
          document_id: 'upload-doc-1',
          title: 'Product Guide',
          page: 1,
          section: 'Overview',
          snippet: 'This guide covers workspace setup and daily usage.',
          rank: 1,
          score: 0.95,
          backend: 'uploads-bm25',
        },
        {
          chunk_id: 'chk_2',
          document_id: 'upload-doc-1',
          title: 'Product Guide',
          page: 2,
          section: 'Billing',
          snippet:
            'Open workspace settings to change billing preferences and payment methods.',
          rank: 2,
          score: 0.4,
          backend: 'uploads-bm25',
        },
      ],
      after: [
        {
          chunk_id: 'chk_2',
          document_id: 'upload-doc-1',
          title: 'Product Guide',
          page: 2,
          section: 'Billing',
          snippet:
            'Open workspace settings to change billing preferences and payment methods.',
          rank: 1,
          score: 0.91,
          backend: 'reranked',
        },
        {
          chunk_id: 'chk_1',
          document_id: 'upload-doc-1',
          title: 'Product Guide',
          page: 1,
          section: 'Overview',
          snippet: 'This guide covers workspace setup and daily usage.',
          rank: 2,
          score: 0.52,
          backend: 'reranked',
        },
      ],
    },
    ...overrides,
  }
}

describe('RerankDemo', () => {
  it('renders only the minimal demo controls and a clear empty state', () => {
    const html = renderToStaticMarkup(
      createElement(RerankDemo, { document: DOCUMENT }),
    )
    const visible = visibleText(html)

    expect(visible).toContain('Reranking Demo')
    expect(visible).toContain('Query')
    expect(visible).toContain('Reranking Strategy')
    expect(visible).toContain('Lexical')
    expect(visible).toContain('Cross-Encoder')
    expect(visible).toContain('LLM')
    expect(visible).toContain('Run Reranking')
    expect(visible).toContain('No comparison yet.')
    expect(html).toContain('id="rerank-demo-query"')
    expect(html).toContain('id="rerank-demo-strategy"')
    expect(html).not.toContain('fallback_used')
    expect(html).not.toContain('candidate_count')
    expect(html).not.toContain('retrieval_top_k')
    expect(html).not.toContain('Technical retrieval details')
    expect(html).not.toContain('Save this retrieval experiment')
  })

  it('shows before and after results with rank, title, snippet, and highlights', () => {
    const html = renderToStaticMarkup(
      createElement(RerankComparison, { result: retrievalResult() }),
    )
    const visible = visibleText(html)

    expect(visible).toContain('Results Comparison')
    expect(visible).toContain('Before Reranking')
    expect(visible).toContain('After Reranking')
    expect(visible).toContain('#1')
    expect(visible).toContain('#2')
    expect(visible).toContain('Product Guide')
    expect(visible).toContain(
      'Open workspace settings to change billing preferences and payment methods.',
    )
    expect(visible).toContain('↑ 1')
    expect(html).toContain('rerank-demo__item--up')
    expect(html).not.toContain('fallback_used')
    expect(html).not.toContain('<table')
  })

  it('shows a plain-language fallback note when Cross-Encoder or LLM is unavailable', () => {
    const cross = renderToStaticMarkup(
      createElement(RerankComparison, {
        result: retrievalResult({
          rerank: {
            ...retrievalResult().rerank!,
            strategy: 'cross_encoder',
            reranker: 'cross_encoder_lexical_proxy',
            fallback_used: true,
            fallback_reason: 'No neural cross-encoder is available.',
            proxy: true,
          },
        }),
      }),
    )
    expect(visibleText(cross)).toContain(
      'Cross-Encoder is not available here, so the Lexical fallback was used.',
    )
    expect(visibleText(cross)).not.toContain('No neural cross-encoder is available.')

    const llm = renderToStaticMarkup(
      createElement(RerankComparison, {
        result: retrievalResult({
          rerank: {
            ...retrievalResult().rerank!,
            strategy: 'llm',
            reranker: 'llm_lexical_fallback',
            fallback_used: true,
            fallback_reason: 'No LLM reranker was provided.',
            proxy: true,
          },
        }),
      }),
    )
    expect(visibleText(llm)).toContain(
      'LLM reranking is not available, so the Lexical fallback was used.',
    )
  })

  it('shows the simulated initial order indicator only when enabled', () => {
    const off = renderToStaticMarkup(
      createElement(RerankComparison, { result: retrievalResult() }),
    )
    expect(visibleText(off)).not.toContain('Simulated initial order')

    const on = renderToStaticMarkup(
      createElement(RerankComparison, {
        result: retrievalResult({
          rerank: {
            ...retrievalResult().rerank!,
            initial_order_simulated: true,
          },
        }),
      }),
    )
    const visible = visibleText(on)
    expect(visible).toContain('Simulated initial order')
    expect(visible).toContain('Before Reranking')
    expect(visible).toContain('After Reranking')
    expect(visible.indexOf('Simulated initial order')).toBeLessThan(
      visible.indexOf('Before Reranking'),
    )
    expect(visible).toContain('↑ 1')
  })

  it('renders meaningful empty and unavailable states', () => {
    const noResults = renderToStaticMarkup(
      createElement(RerankComparison, {
        result: retrievalResult({
          rerank: {
            ...retrievalResult().rerank!,
            before: [],
            after: [],
          },
        }),
      }),
    )
    expect(visibleText(noResults)).toContain('No matching results.')

    const unavailable = renderToStaticMarkup(
      createElement(RerankComparison, {
        result: {
          ...retrievalResult(),
          available: false,
          reason: 'No retriever is available.',
        },
      }),
    )
    expect(visibleText(unavailable)).toContain('Reranking is unavailable.')
    expect(visibleText(unavailable)).toContain('No retriever is available.')

    const noDocument = renderToStaticMarkup(
      createElement(RerankDemo, {}),
    )
    expect(visibleText(noDocument)).toContain('No document selected.')
  })
})
