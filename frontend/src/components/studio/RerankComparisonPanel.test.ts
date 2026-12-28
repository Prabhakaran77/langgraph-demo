import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import type {
  StudioRerankRecord,
  StudioRerankSummary,
  StudioRetrievalResponse,
} from '../../api/studio'
import { RetrievalResults } from './RetrievalLab'
import RerankComparisonPanel from './RerankComparisonPanel'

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

function record(
  chunkId: string,
  title: string,
  section: string,
  page: number,
  rank: number,
  score: number,
): StudioRerankRecord {
  return {
    chunk_id: chunkId,
    document_id: `doc-${chunkId}`,
    title,
    section,
    page,
    source: `${chunkId}.md`,
    rank,
    score,
    backend: 'memory',
  }
}

function rerankSummary(
  overrides: Partial<StudioRerankSummary> = {},
): StudioRerankSummary {
  return {
    enabled: true,
    strategy: 'cross_encoder',
    reranker: 'cross_encoder',
    model: 'cross-encoder/ms-marco-MiniLM-L-6-v2',
    model_name: 'cross-encoder/ms-marco-MiniLM-L-6-v2',
    retrieval_top_k: 3,
    rerank_top_n: 2,
    candidate_k: 3,
    candidate_count: 3,
    backend_candidate_count: 3,
    output_count: 2,
    source_backend: 'memory',
    fallback_used: false,
    fallback_reason: '',
    fallback_reranker: '',
    proxy: false,
    reordered: true,
    dropped_unauthorized: 0,
    rejected_outputs: 0,
    latency_ms: 1.25,
    before: [
      record('chk_1', 'Cafeteria Menu', 'Menu', 2, 1, 0.95),
      record('chk_2', 'VPN Install Guide', 'Install', 1, 2, 0.62),
      record('chk_3', 'VPN Password Guide', 'Reset', 4, 3, 0.31),
    ],
    after: [
      record('chk_3', 'VPN Password Guide', 'Reset', 4, 1, 0.97),
      record('chk_2', 'VPN Install Guide', 'Install', 1, 2, 0.55),
    ],
    ...overrides,
  }
}

describe('RerankComparisonPanel', () => {
  it('renders a genuine Cross-Encoder comparison from backend metadata', () => {
    const html = renderToStaticMarkup(
      createElement(RerankComparisonPanel, { rerank: rerankSummary() }),
    )
    const visible = visibleText(html)

    expect(visible).toContain('RAG Reranking comparison')
    expect(visible).toContain('Genuine Cross-Encoder execution')
    expect(visible).toContain('Strategy cross_encoder')
    expect(visible).toContain('Reranker cross_encoder')
    expect(visible).toContain('Model cross-encoder/ms-marco-MiniLM-L-6-v2')
    expect(visible).toContain('fallback_used false')
    expect(visible).toContain('fallback_reason None')
    expect(visible).toContain('proxy false')
    expect(visible).toContain('Candidate count 3')
    expect(visible).toContain('Final result count 2')

    expect(visible).toContain('Initial retrieval results')
    expect(visible).toContain('Final reranked results')
    expect(visible).toContain('Rank movement for each chunk')
    expect(visible).toContain('#1 score 0.950 Cafeteria Menu · Menu · page 2')
    expect(visible).toContain(
      '#1 score 0.970 VPN Password Guide · Reset · page 4',
    )
    expect(visible).toContain('↑ 2 (moved up 2)')
    expect(visible).toContain('→ 0 (unchanged)')
    expect(visible).toContain('Dropped from final results')
    expect(visible).not.toContain('Lexical fallback')
  })

  it('labels a proxied or failed Cross-Encoder as an explicit lexical fallback', () => {
    const html = renderToStaticMarkup(
      createElement(RerankComparisonPanel, {
        rerank: rerankSummary({
          reranker: 'cross_encoder_lexical_proxy',
          model: 'lexical-overlap-v1',
          model_name: 'lexical-overlap-v1',
          fallback_used: true,
          fallback_reason:
            'No neural cross-encoder is available; using the deterministic lexical cross-encoder proxy.',
          fallback_reranker: 'lexical_proxy',
          proxy: true,
        }),
      }),
    )
    const visible = visibleText(html)

    expect(visible).toContain(
      'Lexical fallback (Cross-Encoder requested)',
    )
    expect(visible).toContain('fallback_used true')
    expect(visible).toContain(
      'fallback_reason No neural cross-encoder is available; using the deterministic lexical cross-encoder proxy.',
    )
    expect(visible).toContain('proxy true')
    expect(visible).toContain('Model lexical-overlap-v1')
    expect(visible).toContain('↑ 2 (moved up 2)')
    expect(visible).not.toContain('Genuine Cross-Encoder execution')
  })

  it('does not label the configured lexical strategy as a genuine cross-encoder', () => {
    const html = renderToStaticMarkup(
      createElement(RerankComparisonPanel, {
        rerank: rerankSummary({
          strategy: 'lexical',
          reranker: 'lexical',
          model: 'lexical-overlap-v1',
          model_name: 'lexical-overlap-v1',
          fallback_used: false,
          fallback_reason: '',
          proxy: false,
        }),
      }),
    )
    const visible = visibleText(html)

    expect(visible).toContain(
      'Lexical proxy (not a neural Cross-Encoder)',
    )
    expect(visible).toContain('fallback_used false')
    expect(visible).toContain('fallback_reason None')
    expect(visible).toContain('proxy false')
    expect(visible).not.toContain('Genuine Cross-Encoder execution')
    expect(visible).not.toContain('Lexical fallback')
  })

  it('reports missing metadata without fabricating records or scores', () => {
    const html = renderToStaticMarkup(
      createElement(RerankComparisonPanel, {
        rerank: {
          enabled: true,
          strategy: 'cross_encoder',
          reranker: 'cross_encoder',
          fallback_used: false,
          fallback_reason: '',
          proxy: false,
          before: [],
          after: [],
        },
      }),
    )
    const visible = visibleText(html)

    expect(visible).toContain('Genuine Cross-Encoder execution')
    expect(visible).toContain('Model Not reported')
    expect(visible).toContain('Candidate count Not reported')
    expect(visible).toContain('Final result count Not reported')
    expect(visible).toContain(
      'No initial retrieval records were reported by the backend.',
    )
    expect(visible).toContain(
      'No final reranked results were reported by the backend.',
    )
    expect(visible).toContain(
      'No before/after candidate records were reported by the backend.',
    )
    expect(visible).not.toContain('0.000')
    expect(html).not.toContain('<table')
  })

  it('is included in RetrievalResults when rerank metadata is present', () => {
    const rerank = rerankSummary()
    const result: StudioRetrievalResponse = {
      available: true,
      source: 'configured',
      technique: 'rerank',
      query: 'reset vpn password',
      policy_version: 'p0-2.1',
      backend: 'reranked',
      k: 2,
      hit_count: 2,
      candidate_count: 3,
      hits: [
        {
          document_id: 'doc-chk_3',
          title: 'VPN Password Guide',
          version: '1.0',
          chunk_id: 'chk_3',
          snippet: 'Reset the VPN password.',
          section: 'Reset',
          page: 4,
          score: 0.97,
          rank: 1,
          backend: 'reranked',
        },
        {
          document_id: 'doc-chk_2',
          title: 'VPN Install Guide',
          version: '1.0',
          chunk_id: 'chk_2',
          snippet: 'Install the VPN client.',
          section: 'Install',
          page: 1,
          score: 0.55,
          rank: 2,
          backend: 'reranked',
        },
      ],
      rerank,
      query_processing: {
        original: 'reset vpn password',
        rewritten: null,
        subqueries: null,
        technique: 'rerank',
        backend: 'reranked',
      },
    }
    const html = renderToStaticMarkup(
      createElement(RetrievalResults, {
        result,
        selectedHit: 0,
        onSelectHit: () => undefined,
        k: '2',
        documentId: 'doc-upload',
        documentTitle: 'VPN Guide',
      }),
    )
    const visible = visibleText(html)

    expect(visible).toContain('RAG Reranking comparison')
    expect(visible).toContain('Genuine Cross-Encoder execution')
    expect(visible).toContain('Initial retrieval results')
    expect(visible).toContain('Final reranked results')
    expect(visible).toContain('Rank movement for each chunk')
    expect(visible).toContain('Candidate count 3')
    expect(visible).toContain('Final result count 2')
  })

  it('is omitted when the backend did not return rerank metadata', () => {
    const result: StudioRetrievalResponse = {
      available: true,
      source: 'configured',
      technique: 'basic',
      query: 'reset vpn password',
      policy_version: 'p0-2.1',
      backend: 'faiss',
      hits: [],
      rerank: null,
    }
    const html = renderToStaticMarkup(
      createElement(RetrievalResults, {
        result,
        selectedHit: 0,
        onSelectHit: () => undefined,
        k: '4',
        documentId: 'doc-upload',
        documentTitle: 'VPN Guide',
      }),
    )
    expect(visibleText(html)).not.toContain('RAG Reranking comparison')
  })
})
