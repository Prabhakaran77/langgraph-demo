import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import type {
  StudioChunkPreview,
  StudioDocumentDetail,
  StudioEmbeddingCandidate,
  StudioEmbeddingModel,
  StudioEvaluationReport,
  StudioRagOverview,
  StudioRetrievalResponse,
  StudioUploadDocument,
  StudioVectorStore,
} from '../../api/studio'
import { strategyExplanation } from './chunkingExplanation'
import { ChunkBox, ChunkDetail } from './ChunkingPlayground'
import EmbeddingLab, { CandidateCard } from './EmbeddingLab'
import { preferredModelId } from './embeddingModelSelection'
import RagDocumentInspector, { DocumentDetail } from './RagDocumentInspector'
import { ReportView } from './EvaluationLabView'
import RetrievalLab, { RetrievalResults } from './RetrievalLab'
import { scoreExplanation } from './retrievalExplanation'
import VectorStoreLab from './VectorStoreLab'

function stripDetails(html: string): string {
  let output = ''
  let depth = 0
  const tokens = html.split(/(<\/?details\b[^>]*>)/i)
  for (const token of tokens) {
    if (/^<details\b/i.test(token)) {
      depth += 1
      continue
    }
    if (/^<\/details>/i.test(token)) {
      depth = Math.max(0, depth - 1)
      continue
    }
    if (depth === 0) output += token
  }
  return output
}

function visibleText(html: string): string {
  return stripDetails(html)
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

describe('strategyExplanation', () => {
  it('explains fixed-size chunking for continuous and page-aware modes', () => {
    const continuous = strategyExplanation('fixed', 1200, 200, 'continuous')
    expect(continuous.title).toBe('How fixed-size chunking works (1200 characters)')
    const continuousText = continuous.paragraphs.join(' ')
    expect(continuousText).toContain('joined into one text stream')
    expect(continuousText).toContain('Page and section boundaries do not reset the window')
    expect(continuousText).toContain('next window starts 1000 characters after')
    expect(continuousText).toContain('middle of a word')
    expect(continuous.example).toContain('0, 1000, 2000')

    const pageAware = strategyExplanation('fixed', 1200, 200, 'page_aware')
    expect(pageAware.title).toBe('How fixed-size chunking works (1200 characters)')
    const pageAwareText = pageAware.paragraphs.join(' ')
    expect(pageAwareText).toContain('blocks (pages or sections)')
    expect(pageAwareText).toContain('Windows restart at the beginning of every block')
    expect(pageAwareText).toContain('last 200 characters of the previous window are repeated')
    expect(pageAwareText).not.toBe(continuousText)

    const noOverlap = strategyExplanation('fixed', 1200, 0, 'continuous')
    expect(noOverlap.paragraphs.join(' ')).toContain('Overlap is 0')
  })

  it('explains recursive, sentence, and heading strategies accurately', () => {
    const recursive = strategyExplanation('recursive', 1600, 200, 'continuous')
    expect(recursive.title).toBe('How recursive chunking works (1600 characters)')
    const recursiveText = recursive.paragraphs.join(' ')
    expect(recursiveText).toContain('blank line (paragraph), newline (line), ". " (sentence), space (word)')
    expect(recursiveText).toContain('Overlap 200 repeats the end of the previous chunk')
    expect(recursive.example).toContain('split at blank lines')

    const sentence = strategyExplanation('sentence', 1200, null, 'continuous')
    expect(sentence.title).toBe('How sentence-based chunking works')
    const sentenceText = sentence.paragraphs.join(' ')
    expect(sentenceText).toContain('sliding window of 3 consecutive sentences')
    expect(sentenceText).toContain('advances by 2 sentences')
    expect(sentenceText).toContain('hard-split into fixed character windows')
    expect(sentenceText).toContain('custom overlap field does not apply')
    expect(sentence.example).toContain('S1–S3 form chunk 1, S3–S5 form chunk 2')

    const heading = strategyExplanation('heading', 1200, 150, 'continuous')
    expect(heading.title).toBe('How heading-based chunking works (1200 characters)')
    const headingText = heading.paragraphs.join(' ')
    expect(headingText).toContain('share the same heading/section and page are merged first')
    expect(headingText).toContain('falls back to the recursive splitter')
    expect(headingText).toContain('Overlap 150 is only applied when a large section has to be split recursively')
    expect(heading.example).toContain('5,000-character "Troubleshooting" section')
  })

  it('explains the additive backend strategies accurately', () => {
    const structure = strategyExplanation('structure', 1800, 100, 'continuous')
    expect(structure.title).toBe(
      'How structure-based chunking works (1800 characters)',
    )
    expect(structure.paragraphs.join(' ')).toContain(
      'Blocks are never merged across section or page boundaries.',
    )
    expect(structure.paragraphs.join(' ')).toContain(
      'Overlap 100 is applied only inside a block that had to be split recursively.',
    )

    const sliding = strategyExplanation('sliding_window', 1200, 200, 'continuous')
    expect(sliding.title).toBe(
      'How sliding-window chunking works (1200 characters)',
    )
    expect(sliding.paragraphs.join(' ')).toContain(
      'looks back from 65% of the window',
    )
    expect(sliding.paragraphs.join(' ')).toContain(
      'fixed step of 1000 characters',
    )
    expect(sliding.paragraphs.join(' ')).toContain(
      'effective overlap can be larger than the configured amount',
    )

    const probe = strategyExplanation('semantic_embedding', 1200, null, 'continuous')
    expect(probe.title).toBe(
      'How the embedding-similarity probe works (1200 characters)',
    )
    expect(probe.paragraphs.join(' ')).toContain(
      'offline fake-hash provider (64 dimensions)',
    )
    expect(probe.paragraphs.join(' ')).toContain(
      'cosine similarity to the previous sentence is at least 0.12',
    )
    expect(probe.paragraphs.join(' ')).toContain('not a semantic model')

    const parent = strategyExplanation('parent_child', 1600, 200, 'continuous')
    expect(parent.title).toBe(
      'How parent–child chunking works (1600 characters)',
    )
    expect(parent.paragraphs.join(' ')).toContain('child size is max(80, size ÷ 4)')
    expect(parent.paragraphs.join(' ')).toContain(
      'parent id, parent ordinal, parent text, parent character count, and the child position',
    )
    expect(parent.example).toContain(
      'child chunks of up to 400 characters',
    )
  })

  it('explains fail-closed semantic chunking and unknown strategies honestly', () => {
    const semantic = strategyExplanation('semantic', null, null, 'continuous')
    expect(semantic.title).toBe('Semantic chunking is not available')
    const semanticText = semantic.paragraphs.join(' ')
    expect(semanticText).toContain('does not implement semantic chunking')
    expect(semanticText).toContain('fails closed with an explicit error')
    expect(semanticText).toContain('fixed-size, recursive, sentence-based, and heading-based')
    expect(semantic.example).toContain('No illustrative example')

    const custom = strategyExplanation('custom', 900, 0, 'continuous')
    expect(custom.title).toBe('custom chunking')
    expect(custom.paragraphs.join(' ')).toContain('900 characters')
  })
})

const CHUNK: StudioChunkPreview = {
  chunk_id: 'chunk-secret-1',
  ordinal: 2,
  section: 'Reset VPN',
  page: 3,
  char_count: 120,
  token_estimate: 30,
  preview: 'To reset the VPN client, open Settings and choose Reset.',
  preview_truncated: false,
  content:
    'To reset the VPN client, open Settings and choose Reset. Then sign in again with your corporate account.',
  content_truncated: false,
  parent_context_available: false,
  metadata: {
    overlap_with_previous: 40,
    char_start: 1200,
    char_end: 1320,
    pages: [3],
    source: 'vpn-guide.md',
    secret_metadata: 'metadata-secret-value',
  },
}

describe('ChunkBox and ChunkDetail', () => {
  it('renders clickable visual chunk boxes with size, page, preview, and overlap', () => {
    const html = renderToStaticMarkup(
      createElement(ChunkBox, {
        chunk: CHUNK,
        active: true,
        onSelect: () => undefined,
      }),
    )
    expect(html).toContain('type="button"')
    expect(html).toContain('aria-pressed="true"')
    expect(html).toContain('learn-chunk-box--active')
    expect(html).toContain('Chunk 2')
    expect(html).toContain('120 chars')
    expect(html).toContain('p.3')
    expect(html).toContain('To reset the VPN client')
    expect(html).toContain('↺ 40 overlap')
  })

  it('shows provenance, overlap, creation note, and hides metadata in details', () => {
    const html = renderToStaticMarkup(
      createElement(ChunkDetail, {
        chunk: CHUNK,
        strategy: 'fixed',
        documentTitle: 'VPN Guide',
        boundaryPolicy: 'page_aware',
      }),
    )
    const visible = visibleText(html)

    expect(visible).toContain('Chunk 2 · Fixed-size')
    expect(visible).toContain('Reset VPN')
    expect(visible).toContain('Page 3')
    expect(visible).toContain('120 characters')
    expect(visible).toContain('characters 1,200–1,320 of the joined document')
    expect(visible).toContain('restarted at this page/section boundary')
    expect(visible).toContain('repeating the last 40 characters of the previous chunk')
    expect(visible).toContain('Then sign in again with your corporate account.')
    expect(visible).toContain('Overlap with the previous chunk')
    expect(visible).toContain('The first 40 characters are repeated from the end of the previous chunk')
    expect(visible).toContain('VPN Guide')
    expect(visible).toContain('40 characters')
    expect(visible).toContain('Source')
    expect(visible).not.toContain('metadata-secret-value')
    expect(html).toContain('Technical metadata for this chunk')
    expect(html).toContain('metadata-secret-value')
  })

  it('explains sentence and heading creation and handles zero overlap', () => {
    const plainChunk: StudioChunkPreview = {
      ...CHUNK,
      metadata: { char_start: 0, char_end: 120 },
    }
    const sentenceHtml = renderToStaticMarkup(
      createElement(ChunkDetail, {
        chunk: plainChunk,
        strategy: 'sentence',
        documentTitle: 'VPN Guide',
        boundaryPolicy: 'continuous',
      }),
    )
    expect(visibleText(sentenceHtml)).toContain('Chunk 2 · Sentence-based')
    expect(visibleText(sentenceHtml)).toContain(
      'groups consecutive sentences from one document block (3 sentences per group, sliding by 2',
    )
    expect(visibleText(sentenceHtml)).not.toContain('Overlap with the previous chunk')
    expect(visibleText(sentenceHtml)).toContain('None')

    const headingHtml = renderToStaticMarkup(
      createElement(ChunkDetail, {
        chunk: { ...CHUNK, metadata: { overlap_with_previous: 0 } },
        strategy: 'heading',
        documentTitle: 'VPN Guide',
        boundaryPolicy: 'continuous',
      }),
    )
    const headingVisible = visibleText(headingHtml)
    expect(headingVisible).toContain('Chunk 2 · Heading-based')
    expect(headingVisible).toContain(
      'comes from the "Reset VPN" section. Same-section blocks were merged; oversized sections fall back to recursive splitting.',
    )

    const parentHtml = renderToStaticMarkup(
      createElement(ChunkDetail, {
        chunk: {
          ...CHUNK,
          metadata: {
            ...CHUNK.metadata,
            parent_ordinal: 2,
            child_ordinal: 1,
            child_count: 3,
            parent_char_count: 900,
          },
        },
        strategy: 'parent_child',
        documentTitle: 'VPN Guide',
        boundaryPolicy: 'continuous',
      }),
    )
    expect(visibleText(parentHtml)).toContain('Chunk 2 · Parent–child')
    expect(visibleText(parentHtml)).toContain(
      'This is child 1 of 3 of parent window 2 (900 parent characters kept in metadata). The larger parent context can be expanded from metadata.',
    )
  })
})

describe('EmbeddingLab', () => {
  const offline: StudioRagOverview['embeddings']['offline'] = {
    available: true,
    model: 'fake-hash-v1',
    dimensions: [128, 384, 1536],
    note: 'Deterministic hashed vectors for plumbing checks, not meaning.',
  }
  const live: StudioRagOverview['embeddings']['live'] = {
    available: false,
    provider: 'gemini',
    model: 'gemini-embedding-001',
    reason: 'Live provider calls are disabled on this server.',
  }
  const ollama: StudioRagOverview['embeddings']['ollama'] = {
    available: false,
    configured: false,
    model: 'nomic-embed-text',
    reason: 'Set OLLAMA_EMBEDDING_MODEL on the server to enable local semantic embeddings.',
  }

  it('asks for a document when none is selected', () => {
    const html = renderToStaticMarkup(
      createElement(EmbeddingLab, { offline, live, ollama }),
    )
    const visible = visibleText(html)

    expect(visible).toContain('No document selected.')
    expect(visible).toContain(
      'Embeddings always describe the current session document.',
    )
    expect(visible).not.toContain(
      'Offline Hashing – Learn How Text Becomes Numbers',
    )
    expect(visible).not.toContain('Hash this text')
    expect(visible).not.toContain('Generate & compare embeddings')
  })

  it('requires Stage 2 chunks before embeddings can run', () => {
    const html = renderToStaticMarkup(
      createElement(EmbeddingLab, {
        offline,
        live,
        ollama,
        document: { ...UPLOAD, chunk_count: 0 },
      }),
    )
    const visible = visibleText(html)

    expect(visible).toContain('This document has no active chunks yet.')
    expect(visible).toContain('Go back to Stage 2 and run chunking')
    expect(visible).not.toContain('Generate & compare embeddings')
  })

  it('starts the interactive embedding experience on the current document', () => {
    const html = renderToStaticMarkup(
      createElement(EmbeddingLab, {
        offline,
        live,
        ollama,
        document: { ...UPLOAD, chunk_count: 2 },
        documentTitle: 'VPN Guide',
      }),
    )
    const visible = visibleText(html)

    expect(visible).toContain('Choose an embedding model')
    expect(visible).toContain('Discovering embedding models…')
    expect(visible).not.toContain('Text becomes a vector')
    expect(visible).toContain('Pick a chunk from vpn-guide.md')
    expect(visible).toContain('These are the active chunks saved in Stage 2.')
    expect(visible).toContain('Watch text become a vector')
    expect(visible).toContain('How does each word contribute?')
    expect(visible).toContain('Compare models on the same chunk')
    expect(visible).toContain('Similarity experiment')
    expect(visible).toContain('Generate embeddings & measure similarity')
    expect(visible).toContain('Add sentence')
    expect(visible).toContain('Remove last')
    expect(visible).not.toContain(
      'Offline Hashing – Learn How Text Becomes Numbers',
    )
    // The chunk list loads in an effect, which does not run during SSR.
    expect(visible).toContain('Loading active chunks…')
  })
})

const OFFLINE_CANDIDATE: StudioEmbeddingCandidate = {
  provider: 'fake',
  model: 'hash-8',
  dimensions: 8,
  available: true,
  reason: '',
  live: false,
  offline_probe: true,
  sample_count: 2,
  vector_values: [0.5, -0.25, 0.125, 0, 0.75, -0.5, 0.25, 0.1],
  query_vector_values: [0.25, 0.5, -0.1, 0.2, 0.3, 0.4, 0.5, 0.6],
  similarities: [0.912, 0.234],
  avg_similarity: 0.573,
  top_match: { index: 0, similarity: 0.912 },
  vector_bytes_estimate: 32,
  note: 'fake candidate technical note',
}

describe('CandidateCard', () => {
  it('labels the offline hash probe honestly and renders actual vector values', () => {
    const html = renderToStaticMarkup(
      createElement(CandidateCard, {
        candidate: OFFLINE_CANDIDATE,
        texts: ['VPN client installation', 'Reset my password'],
      }),
    )
    const visible = visibleText(html)

    expect(visible).toContain('Offline hash probe')
    expect(visible).toContain('Measured · hash probe')
    expect(visible).toContain('deterministic hash probe')
    expect(visible).toContain('This is a deterministic bag-of-words hash, not a semantic model.')
    expect(visible).toContain('similar words score higher, similar meanings do not.')
    expect(visible).toContain('8 dimensions')
    expect(visible).toContain('32 bytes')
    expect(visible).toContain('Average similarity')
    expect(visible).toContain('0.573')
    expect(visible).toContain('Vector values')
    expect(visible).toContain('first 8 of 8 dimensions')
    expect(visible).toContain('0.5')
    expect(visible).toContain('-0.25')
    expect(visible).toContain('Query vector')
    expect(visible).toContain('first 8 of 8 values')
    expect(visible).toContain('Query vs samples')
    expect(visible).toContain('Closest: sample 1 (0.912)')
    expect(visible).toContain('VPN client installation')
    expect(visible).toContain('0.912')
    expect(visible).toContain('shared words are the only reason texts look similar')
    expect(visible).not.toContain('fake candidate technical note')
    expect(html).toContain('Technical measurements for this candidate')
    expect(html).toContain('fake candidate technical note')
  })

  it('offers a disclosure for very wide vectors and renders live semantic candidates', () => {
    const wide: StudioEmbeddingCandidate = {
      ...OFFLINE_CANDIDATE,
      dimensions: 16,
      vector_values: Array.from({ length: 16 }, (_, index) => index / 10),
    }
    const wideHtml = renderToStaticMarkup(
      createElement(CandidateCard, { candidate: wide, texts: ['one'] }),
    )
    expect(wideHtml).toContain('Inspect all 16 vector values')

    const liveHtml = renderToStaticMarkup(
      createElement(CandidateCard, {
        candidate: {
          provider: 'ollama',
          model: 'nomic-embed-text',
          dimensions: 4,
          available: true,
          reason: '',
          live: true,
          offline_probe: false,
          vector_values: [0.1, 0.2, 0.3, 0.4],
          similarities: [0.8],
          top_match: { index: 0, similarity: 0.8 },
          note: 'Real local semantic vectors returned by Ollama.',
        },
        texts: ['VPN install'],
      }),
    )
    const liveVisible = visibleText(liveHtml)
    expect(liveVisible).toContain('Local Ollama')
    expect(liveVisible).toContain('Measured · live')
    expect(liveVisible).toContain('semantic embeddings')
    expect(liveVisible).toContain('Real local semantic vectors returned by Ollama.')
    expect(liveVisible).toContain('Real embedding models place related meanings closer together.')
    expect(liveVisible).not.toContain('not a semantic model')
  })

  it('renders unavailable providers with their reason and no fake vectors', () => {
    const html = renderToStaticMarkup(
      createElement(CandidateCard, {
        candidate: {
          provider: 'gemini',
          model: 'gemini-embedding-001',
          dimensions: 1536,
          available: false,
          reason: 'Live provider calls are disabled on this server.',
          live: false,
        },
        texts: ['VPN install'],
      }),
    )
    const visible = visibleText(html)
    expect(visible).toContain('Google Gemini')
    expect(visible).toContain('Unavailable')
    expect(visible).toContain('Live provider calls are disabled on this server.')
    expect(visible).not.toContain('Vector values')
    expect(html).not.toContain('Technical measurements for this candidate')
  })
})

function embeddingModel(
  overrides: Partial<StudioEmbeddingModel>,
): StudioEmbeddingModel {
  return {
    id: 'fake:fake-hash-v1',
    provider: 'fake',
    provider_label: 'Offline hash probe',
    model: 'fake-hash-v1',
    local: true,
    available: true,
    reason: '',
    dimensions: 128,
    ...overrides,
  }
}

describe('preferredModelId', () => {
  const fake = embeddingModel({})
  const gemini = embeddingModel({
    id: 'gemini:gemini-embedding-2',
    provider: 'gemini',
    provider_label: 'Google Gemini',
    model: 'gemini-embedding-2',
    local: false,
    dimensions: 1536,
  })
  const ollamaNomic = embeddingModel({
    id: 'ollama:nomic-embed-text:latest',
    provider: 'ollama',
    provider_label: 'Local Ollama',
    model: 'nomic-embed-text:latest',
    dimensions: 768,
  })
  const ollamaOther = embeddingModel({
    id: 'ollama:mxbai-embed-large:latest',
    provider: 'ollama',
    provider_label: 'Local Ollama',
    model: 'mxbai-embed-large:latest',
    dimensions: 1024,
  })

  it('prefers a verified local Ollama model when available', () => {
    expect(preferredModelId([fake, gemini, ollamaOther, ollamaNomic])).toBe(
      ollamaNomic.id,
    )
    expect(preferredModelId([fake, gemini, ollamaOther])).toBe(ollamaOther.id)
    expect(
      preferredModelId([
        fake,
        gemini,
        { ...ollamaNomic, available: false },
      ]),
    ).toBe(gemini.id)
  })

  it('keeps the offline probe only as a clearly labeled fallback', () => {
    expect(preferredModelId([fake])).toBe(fake.id)
    expect(preferredModelId([fake, gemini])).toBe(gemini.id)
  })
})

const UPLOAD: StudioUploadDocument = {
  id: 'upload-doc-1',
  document_id: 'upload-doc-1',
  filename: 'vpn-guide.md',
  title: 'VPN Guide',
  source_type: 'markdown',
  version: 'v3',
  tenant_id: 'tenant-secret',
  acl_tags: ['acl-secret'],
  tags: [],
  synthetic: false,
  language: 'en',
  checksum: 'checksum-secret',
  size_bytes: 2048,
  uploaded_at: '2026-01-01T00:00:00Z',
  block_count: 2,
  chunk_count: 2,
  token_estimate: 120,
}

const VECTOR_STORE: StudioVectorStore = {
  available: true,
  read_only: true,
  faiss: {
    available: true,
    backend: 'faiss',
    read_only: true,
    index: { total_vectors: 5, dimension: 8 },
    accessible_document_count: 1,
    accessible_chunk_count: 1,
    denied_chunk_count: 2,
    scanned_chunks: 3,
    embedding: { dimension: 8, model: 'embed-model-secret', available: true },
    vectors: { available: true, reason: 'Reconstructed stored vectors for authorized records.' },
    chunks: [
      {
        chunk_id: 'faiss-chunk-secret',
        document_id: 'faiss-doc-secret',
        title: 'VPN Guide',
        version: 'v1',
        page: 2,
        section: 'Reset VPN',
        tenant_id: 'tenant-secret',
        acl_tags: ['acl-secret'],
        strategy: 'recursive',
        content_preview: 'Open Settings and choose Reset VPN to clear the saved profile.',
        content_truncated: false,
        vector_preview: [0.5, -0.25, 0.125, 0, 0.75, -0.5, 0.25, 0.1],
        vector_values: [0.5, -0.25, 0.125, 0, 0.75, -0.5, 0.25, 0.1],
        vector_dimension: 8,
      },
    ],
    note: 'FAISS note secret',
  },
  pgvector: {
    available: false,
    backend: 'pgvector',
    configured: false,
    schema: 'secret_schema',
    reason: 'PostgreSQL is not configured on this runtime.',
  },
  uploads: {
    available: true,
    count: 1,
    chunk_count: 2,
    token_estimate: 120,
    process_local: true,
    documents: [
      {
        document_id: 'upload-doc-1',
        filename: 'vpn-guide.md',
        source_type: 'markdown',
        chunk_count: 2,
        uploaded_at: '2026-01-01T00:00:00Z',
      },
    ],
  },
  policy_version: 'policy-secret-v7',
}

describe('VectorStoreLab', () => {
  const storeWithSession: StudioVectorStore = {
    ...VECTOR_STORE,
    session: {
      available: true,
      scope: 'access_fingerprint',
      document_count: 1,
      vector_count: 1,
      process_local: true,
      note: 'Session vectors live in process memory.',
      documents: [
        {
          document_id: 'upload-doc-1',
          filename: 'vpn-guide.md',
          title: 'VPN Guide',
          chunk_count: 2,
          vector_count: 1,
          embedding: { status: 'completed', provider: 'fake' },
          workflow_embedding: {
            provider: 'fake',
            model: 'fake-hash-v1',
            dimensions: 8,
          },
          vectors: [
            {
              chunk_id: 'chk_session_1',
              ordinal: 2,
              page: 1,
              section: 'Reset VPN',
              content:
                'Open Settings and choose Reset VPN. This clears the saved profile.',
              content_preview: 'Open Settings and choose Reset VPN.',
              content_truncated: false,
              char_count: 66,
              dimensions: 8,
              vector_preview: [0.5, -0.25, 0.125, 0, 0.75, -0.5, 0.25, 0.1],
              vector_values: [0.5, -0.25, 0.125, 0, 0.75, -0.5, 0.25, 0.1],
              vector_norm: 1.02,
              normalized: true,
              provider: 'fake',
              provider_label: 'Offline hash probe',
              model: 'fake-hash-v1',
              model_id: 'fake:fake-hash-v1',
              created_at: '2026-01-01T00:00:00Z',
              provenance: {
                stage: 'stage3_embedding_lab',
                source_document_id: 'upload-doc-1',
              },
            },
          ],
        },
      ],
    },
  }

  it('shows summary cards, count explanations, and interactive session records', () => {
    const html = renderToStaticMarkup(
      createElement(VectorStoreLab, {
        store: storeWithSession,
        document: { ...UPLOAD, vector_count: 1 },
        busy: false,
        error: '',
        onRefresh: () => undefined,
      }),
    )
    const visible = visibleText(html)

    expect(visible).toContain('How a chunk becomes a stored vector')
    expect(visible).not.toContain('Vector storage and nearest-neighbour search')
    for (const step of [
      'Document',
      'Text',
      'Chunks',
      'Embeddings',
      'Metadata',
      'Stored vectors',
    ]) {
      expect(visible).toContain(step)
    }
    expect(visible).toContain('Vector storage at a glance')
    for (const card of [
      'Documents processed',
      'Chunks created',
      'Embeddings generated',
      'Vector dimensions',
      'Stored vector records',
      'Storage backend',
    ]) {
      expect(visible).toContain(card)
    }
    expect(visible).toContain('These counts mean different things')
    expect(visible).toContain('Why do we need vector storage?')
    expect(visible).toContain('What is metadata?')
    expect(visible).toContain('Chunk records: text → vector')
    expect(visible).toContain('1 stored record(s)')
    expect(visible).toContain('Active chunks')
    expect(visible).toContain('Stored vectors')
    expect(visible).toContain('Chunk 2')
    expect(visible).toContain(
      'Open Settings and choose Reset VPN. This clears the saved profile.',
    )
    expect(visible).toContain('chk_session_1')
    expect(visible).toContain('Embedding model')
    expect(visible).toContain('fake-hash-v1')
    expect(visible).toContain('Dimensions')
    expect(visible).toContain('Storage status')
    expect(visible).toContain('Stored in temporary session memory')
    expect(visible).toContain('Embedding values')
    expect(visible).toContain('Preview of the first 8 of 8 numbers')
    expect(html).toContain(
      'Advanced details: full vector and storage metadata',
    )
    expect(html).toContain('Inspect all 8 vector values')
    expect(visible).toContain(
      'Temporary session record, not shared storage',
    )
    expect(visible).toContain('Session vectors live in process memory.')

    // Shared/system records are separated into a read-only disclosure.
    expect(html).toContain('Shared FAISS / pgvector reference')
    expect(html).toContain('Separate storage, separate counts')
    expect(html).toContain('PostgreSQL vector store (pgvector)')
    expect(html).toContain('Technical record details')
  })

  it('labels persisted pgvector records as persistent, not process memory', () => {
    const html = renderToStaticMarkup(
      createElement(VectorStoreLab, {
        store: {
          ...storeWithSession,
          session: {
            ...storeWithSession.session!,
            backend: 'pgvector',
            persistent: true,
            process_local: false,
            note: 'Read from PostgreSQL + pgvector for your access scope.',
          },
        },
        document: { ...UPLOAD, vector_count: 1 },
        busy: false,
        error: '',
        onRefresh: () => undefined,
      }),
    )
    const visible = visibleText(html)

    expect(visible).toContain('PostgreSQL + pgvector')
    expect(visible).toContain('Stored in PostgreSQL + pgvector')
    expect(visible).toContain(
      'Persisted upload record, not the shared corpus index',
    )
    expect(visible).toContain('Read from PostgreSQL + pgvector for your access scope.')
    expect(visible).toContain('Stored chunks')
    expect(visible).not.toContain('Stored in temporary session memory')
  })

  it('is honest when the current document has no session vectors', () => {
    const html = renderToStaticMarkup(
      createElement(VectorStoreLab, {
        store: {
          ...storeWithSession,
          session: {
            ...storeWithSession.session!,
            documents: [],
            vector_count: 0,
            document_count: 0,
          },
        },
        document: { ...UPLOAD, vector_count: 0 },
        busy: false,
        error: '',
        onRefresh: () => undefined,
      }),
    )
    const visible = visibleText(html)
    expect(visible).toContain('No session vectors for this document yet.')
    expect(visible).toContain('Run Stage 2 chunking and Stage 3 embeddings')

    const empty = renderToStaticMarkup(
      createElement(VectorStoreLab, {
        store: VECTOR_STORE,
        busy: false,
        error: '',
        onRefresh: () => undefined,
      }),
    )
    expect(visibleText(empty)).toContain('No document selected.')
  })

  it('keeps shared index unavailability inside the reference disclosure', () => {
    const html = renderToStaticMarkup(
      createElement(VectorStoreLab, {
        store: {
          ...VECTOR_STORE,
          faiss: {
            available: false,
            backend: 'faiss',
            reason:
              'No configured FAISS vector store is attached to this runtime.',
          },
        },
        document: { ...UPLOAD, vector_count: 0 },
        busy: false,
        error: '',
        onRefresh: () => undefined,
      }),
    )
    expect(html).toContain('Shared FAISS / pgvector reference')
    expect(html).toContain('No shared vector index is attached')
    expect(html).toContain(
      'No configured FAISS vector store is attached to this runtime.',
    )
  })
})

function retrievalResponse(
  overrides: Partial<StudioRetrievalResponse> = {},
): StudioRetrievalResponse {
  return {
    available: true,
    source: 'uploads',
    technique: 'basic',
    query: 'reset vpn',
    hits: [],
    policy_version: 'rag-policy-v7',
    ...overrides,
  }
}

const BM25_RESULT: StudioRetrievalResponse = retrievalResponse({
  sources_used: ['uploads'],
  k: 4,
  backend: 'uploads-bm25',
  latency_ms: 12,
  hits: [
    {
      document_id: 'doc-secret-1',
      title: 'VPN Guide',
      version: 'v1-secret',
      chunk_id: 'chunk-secret-1',
      snippet: 'Open Settings and choose Reset VPN.',
      page: 3,
      section: 'Reset VPN',
      score: 0.75,
      rank: 1,
      backend: 'uploads-bm25',
    },
    {
      document_id: 'doc-secret-2',
      title: 'Support FAQ',
      version: 'v2-secret',
      chunk_id: 'chunk-secret-2',
      snippet: 'Contact the helpdesk for account recovery.',
      section: 'Support',
      score: 0.25,
      rank: 2,
      backend: 'uploads-bm25',
    },
  ],
  hit_count: 2,
  top_score: 0.75,
  query_processing: {
    original: 'reset vpn',
    rewritten: null,
    subqueries: null,
    technique: 'basic',
    backend: 'uploads-bm25',
  },
  embedding: {
    available: false,
    backend: 'bm25',
    reason: 'BM25 lexical retrieval scores terms directly and does not embed the query.',
  },
  notes: ['Lexical BM25 search over uploaded documents.'],
})

function renderResults(
  result: StudioRetrievalResponse,
  selectedHit = 0,
): string {
  return renderToStaticMarkup(
    createElement(RetrievalResults, {
      result,
      selectedHit,
      onSelectHit: () => undefined,
      k: '4',
      documentId: 'upload-doc-1',
      documentTitle: 'VPN Guide',
    }),
  )
}

describe('RetrievalLab', () => {
  it('scopes searches to the current document or the shared corpus', () => {
    const html = renderToStaticMarkup(
      createElement(RetrievalLab, {
        document: { ...UPLOAD, chunk_count: 2 },
        configuredAvailable: false,
      }),
    )
    const visible = visibleText(html)
    expect(visible).toContain('Ask a question')
    expect(visible).toContain('Your question')
    expect(html).toContain('What do you want to find?')
    expect(visible).toContain('Search in')
    expect(visible).toContain('This document only — vpn-guide.md')
    expect(visible).toContain('Shared knowledge base (demo corpus)')
    expect(visible).toContain('unavailable here')
    expect(visible).toContain(
      'Searches only the active chunks of this document',
    )
    expect(visible).toContain('Top results')
    expect(visible).toContain('Enable Reranking')
    expect(html).toContain('id="studio-enable-reranking"')
    expect(visible).not.toContain('Initial candidates (Top-K)')
    expect(visible).not.toContain('Reranking strategy')
    expect(visible).toContain('Search')
    expect(visible).toContain('Inspect matches & scores')
    expect(visible).toContain('No search yet.')
    expect(visible).not.toContain('Both sources')
    // Technique choices are progressive disclosure under <details>.
    expect(visible).not.toContain('Query rewrite')
    expect(html).toContain('Advanced options: retrieval technique')
    expect(html).toContain('Query rewrite')
  })

  it('shows optional reranking controls and strategy guidance when enabled', () => {
    const html = renderToStaticMarkup(
      createElement(RetrievalLab, {
        document: { ...UPLOAD, chunk_count: 2 },
        configuredAvailable: false,
        initialEnableReranking: true,
        defaultRetrievalTopK: 8,
        defaultRerankTopN: 3,
        defaultRerankStrategy: 'llm',
      }),
    )
    const visible = visibleText(html)
    expect(visible).toContain('Enable Reranking')
    expect(visible).toContain('Reranking strategy')
    expect(visible).toContain('LLM Reranking')
    expect(visible).toContain(
      'Uses an LLM to assess and reorder retrieved documents.',
    )
    expect(visible).toContain('Not configured')
    expect(visible).toContain('Initial candidates (Top-K)')
    expect(visible).toContain('Final results (Top-N)')
    expect(visible).toContain('Top 8 candidates → Top 3')
    expect(visible).toContain('LLM Reranking')
    expect(visible).not.toContain('Top results')
    expect(html).toContain('value="8"')
    expect(html).toContain('value="3"')
  })

  it('asks for an uploaded document first', () => {
    const html = renderToStaticMarkup(
      createElement(RetrievalLab, { configuredAvailable: true }),
    )
    const visible = visibleText(html)
    expect(visible).toContain('No document selected.')
    expect(visible).not.toContain('Ask a question')
  })

  it('renders BM25 retrieval results with honest scores and query-embedding explanation', () => {
    const html = renderResults(BM25_RESULT)
    const visible = visibleText(html)

    expect(visible).toContain('2 matches for “reset vpn”')
    expect(visible).toContain('My uploaded documents · top 4')
    expect(visible).toContain('What actually ran')
    expect(visible).toContain('Keyword search over my uploads (BM25)')
    expect(visible).toContain('BM25 keyword search')
    expect(visible).toContain('Query embedding')
    expect(visible).toContain('BM25 lexical retrieval scores terms directly and does not embed the query.')
    expect(visible).toContain('How these scores work')
    expect(visible).toContain('raw ÷ (raw + 1)')
    expect(visible).toContain('They measure term matching, not meaning.')
    expect(visible).toContain('#1')
    expect(visible).toContain('VPN Guide')
    expect(visible).toContain('Reset VPN')
    expect(visible).toContain('page 3')
    expect(visible).toContain('0.750')
    expect(visible).toContain('#2')
    expect(visible).toContain('Support FAQ')
    expect(visible).toContain('0.250')
    expect(visible).toContain('Match 1')
    expect(visible).toContain('Open Settings and choose Reset VPN.')
    expect(visible).toContain('#1 of 2')
    expect(visible).toContain('Keyword search (BM25)')
    expect(visible).toContain('Lexical BM25 search over uploaded documents.')

    expect(visible).not.toContain('doc-secret-1')
    expect(visible).not.toContain('chunk-secret-1')
    expect(visible).not.toContain('uploads-bm25')
    expect(visible).not.toContain('rag-policy-v7')
    expect(visible).not.toContain('v1-secret')
    expect(html).toContain('Save this retrieval experiment')
    expect(html).toContain('Technical retrieval details')
  })

  it('renders real semantic upload retrieval with embeddings and cosine scores', () => {
    const semantic: StudioRetrievalResponse = retrievalResponse({
      sources_used: ['uploads'],
      k: 4,
      backend: 'uploads-semantic',
      latency_ms: 9,
      hits: [
        {
          document_id: 'doc-secret-1',
          title: 'VPN Guide',
          version: 'v1-secret',
          chunk_id: 'chunk-secret-1',
          snippet: 'Install the VPN client from the portal.',
          section: 'Install',
          score: 0.82,
          rank: 1,
          backend: 'uploads-semantic',
        },
      ],
      hit_count: 1,
      top_score: 0.82,
      query_processing: {
        original: 'reset vpn',
        rewritten: null,
        subqueries: null,
        technique: 'basic',
        backend: 'uploads-semantic',
      },
      embedding: {
        available: true,
        backend: 'ollama',
        model: 'nomic-embed-text:latest',
        model_id: 'ollama:nomic-embed-text:latest',
        dimensions: 8,
        vector_preview: [0.25, -0.125],
        latency_ms: 3,
        note: 'Query embedded with the same stored model (ollama:nomic-embed-text:latest) using 8 dimensions.',
      },
      notes: ['Upload retrieval used the stored session model.'],
    })
    const html = renderResults(semantic)
    const visible = visibleText(html)

    expect(visible).toContain('Semantic search over my uploads (embeddings)')
    expect(visible).toContain('Semantic search (embeddings)')
    expect(visible).toContain('Query embedding')
    expect(visible).toContain(
      'embedded your query into 8 dimensions before searching',
    )
    expect(visible).toContain(
      'Query embedded with the same stored model (ollama:nomic-embed-text:latest) using 8 dimensions.',
    )
    expect(visible).toContain('0.820')
    expect(visible).toContain('cosine similarities')
    expect(visible).not.toContain('Keyword search (BM25)')
    expect(visible).not.toContain('keyword matching (BM25)')
    expect(html).toContain('0.25')
  })

  it('explains semantic availability in the upload form only for real embeddings', () => {
    const bm25Html = renderToStaticMarkup(
      createElement(RetrievalLab, {
        document: { ...UPLOAD, chunk_count: 2 },
        configuredAvailable: false,
      }),
    )
    expect(visibleText(bm25Html)).toContain(
      'Searches only the active chunks of this document with keyword matching (BM25). It is not embedded or vector-indexed here.',
    )

    const semanticHtml = renderToStaticMarkup(
      createElement(RetrievalLab, {
        document: {
          ...UPLOAD,
          chunk_count: 2,
          embedding: {
            status: 'completed',
            provider: 'ollama',
            provider_label: 'Ollama (local)',
            model: 'nomic-embed-text',
            model_id: 'ollama:nomic-embed-text',
            dimensions: 8,
            reason: '',
          },
        },
        configuredAvailable: false,
      }),
    )
    const visible = visibleText(semanticHtml)
    expect(visible).toContain('semantic vector similarity')
    expect(visible).toContain('Ollama (local) embedding model (nomic-embed-text)')
  })

  it('reports a rewritten query and decomposition sub-queries exactly as executed', () => {
    const rewriteHtml = renderResults(
      retrievalResponse({
        technique: 'rewrite',
        backend: 'uploads-bm25',
        sources_used: ['uploads'],
        rewritten_query: 'reset password help',
        query_processing: {
          original: 'reset vpn',
          rewritten: 'reset password help',
          subqueries: null,
          technique: 'rewrite',
          backend: 'uploads-bm25',
        },
        hits: [
          {
            document_id: 'doc-1',
            title: 'VPN Guide',
            version: 'v1',
            chunk_id: 'c1',
            snippet: 'Reset instructions.',
            section: 'Reset',
            score: 0.5,
            rank: 1,
            backend: 'uploads-bm25',
          },
        ],
        hit_count: 1,
      }),
    )
    const rewriteVisible = visibleText(rewriteHtml)
    expect(rewriteVisible).toContain('Query rewrite')
    expect(rewriteVisible).toContain('Query rewritten')
    expect(rewriteVisible).toContain('Searched as: “reset password help”')
    expect(rewriteVisible).toContain('raw ÷ (raw + 1)')

    const decomposeHtml = renderResults(
      retrievalResponse({
        technique: 'decompose',
        backend: 'decomposed',
        sources_used: ['uploads'],
        subqueries: ['install vpn client', 'reset vpn password'],
        query_processing: {
          original: 'install and reset',
          rewritten: null,
          subqueries: ['install vpn client', 'reset vpn password'],
          technique: 'decompose',
          backend: 'decomposed',
        },
        hits: [],
      }),
    )
    const decomposeVisible = visibleText(decomposeHtml)
    expect(decomposeVisible).toContain('Decompose + rerank')
    expect(decomposeVisible).toContain('Split into 2 sub-queries')
    expect(decomposeVisible).toContain('Sub-query: install vpn client')
    expect(decomposeVisible).toContain('Sub-query: reset vpn password')
    expect(decomposeVisible).toContain(
      '0.45 × content-word overlap + 0.25 × title overlap + 0.15 × section overlap + 0.15 × previous score',
    )
    expect(decomposeVisible).toContain('No matches for that query.')
    expect(decomposeVisible).toContain('Try different words, increase the number of results, or search a different source.')
  })

  it('shows initial and final rankings when optional reranking is enabled', () => {
    const result = retrievalResponse({
      source: 'uploads',
      technique: 'basic',
      backend: 'reranked',
      k: 2,
      sources_used: ['uploads'],
      hits: [
        {
          document_id: 'doc-1',
          title: 'Product Guide',
          version: '1.0',
          chunk_id: 'c2',
          snippet: 'Final first result.',
          section: 'Billing',
          score: 0.9,
          rank: 1,
          backend: 'reranked',
        },
        {
          document_id: 'doc-1',
          title: 'Product Guide',
          version: '1.0',
          chunk_id: 'c1',
          snippet: 'Final second result.',
          section: 'Overview',
          score: 0.5,
          rank: 2,
          backend: 'reranked',
        },
      ],
      hit_count: 2,
      optional_reranking: {
        enabled: true,
        strategy: 'cross_encoder',
        retrieval_top_k: 5,
        rerank_top_n: 2,
        fallback_used: true,
        fallback_reason: 'cross-encoder scoring failed (RuntimeError)',
        proxy: true,
        initial_count: 2,
        final_count: 2,
      },
      rerank: {
        enabled: true,
        strategy: 'cross_encoder',
        reranker: 'cross_encoder',
        model: 'fake-cross-encoder',
        model_name: 'fake-cross-encoder',
        retrieval_top_k: 5,
        rerank_top_n: 2,
        candidate_k: 5,
        candidate_count: 2,
        output_count: 2,
        source_backend: 'memory',
        fallback_used: true,
        fallback_reason: 'cross-encoder scoring failed (RuntimeError)',
        fallback_reranker: 'lexical_fallback',
        proxy: true,
        reordered: true,
        dropped_unauthorized: 0,
        rejected_outputs: 0,
        latency_ms: 1.5,
        before: [
          {
            chunk_id: 'c1',
            document_id: 'doc-1',
            title: 'Product Guide',
            filename: 'product-guide.md',
            section: 'Overview',
            snippet: 'Initial first result.',
            rank: 1,
            score: 0.7,
            backend: 'memory',
          },
          {
            chunk_id: 'c2',
            document_id: 'doc-1',
            title: 'Product Guide',
            filename: 'product-guide.md',
            section: 'Billing',
            snippet: 'Initial second result.',
            rank: 2,
            score: 0.4,
            backend: 'memory',
          },
        ],
        after: [
          {
            chunk_id: 'c2',
            document_id: 'doc-1',
            title: 'Product Guide',
            filename: 'product-guide.md',
            section: 'Billing',
            snippet: 'Final first result.',
            rank: 1,
            score: 0.9,
            backend: 'reranked',
          },
          {
            chunk_id: 'c1',
            document_id: 'doc-1',
            title: 'Product Guide',
            filename: 'product-guide.md',
            section: 'Overview',
            snippet: 'Final second result.',
            rank: 2,
            score: 0.5,
            backend: 'reranked',
          },
        ],
      },
    })
    const visible = visibleText(renderResults(result))
    expect(visible).toContain('Reranking strategy')
    expect(visible).toContain('Cross-Encoder')
    expect(visible).toContain('Initial Retrieval Results')
    expect(visible).toContain('After Reranking')
    expect(visible).toContain('↑ 1')
    expect(visible).toContain(
      'Cross-Encoder scoring failed, so the Lexical fallback was used.',
    )
    expect(visible).not.toContain('fallback_used')
  })

  it('labels upload-only hybrid fusion as keyword lists only', () => {
    const html = renderResults(
      retrievalResponse({
        technique: 'hybrid',
        backend: 'hybrid',
        sources_used: ['uploads'],
        query_processing: {
          original: 'reset vpn',
          rewritten: null,
          subqueries: null,
          technique: 'hybrid',
          backend: 'hybrid',
        },
      }),
    )
    const visible = visibleText(html)
    expect(visible).toContain('Hybrid rank fusion (keyword lists only)')
    expect(visible).toContain('100 ÷ (60 + rank), capped at 1')
    expect(visible).not.toContain('vectors involved')
  })

  it('shows a real query embedding preview for vector backends', () => {
    const html = renderResults(
      retrievalResponse({
        source: 'configured',
        technique: 'basic',
        backend: 'faiss',
        sources_used: ['configured'],
        k: 4,
        query_processing: {
          original: 'reset vpn',
          rewritten: null,
          subqueries: null,
          technique: 'basic',
          backend: 'faiss',
        },
        embedding: {
          available: true,
          backend: 'faiss',
          model: 'embed-model-secret',
          dimensions: 4,
          vector_preview: [0.1, 0.2, -0.3, 0.4],
          note: 'Query embedded with the configured model.',
        },
        hits: [
          {
            document_id: 'doc-config-1',
            title: 'Shared VPN KB',
            version: 'v1',
            chunk_id: 'chunk-config-1',
            snippet: 'Install the client.',
            section: 'Install',
            score: 0.8,
            rank: 1,
            backend: 'faiss',
          },
        ],
        hit_count: 1,
      }),
    )
    const visible = visibleText(html)
    expect(visible).toContain('Shared knowledge base · top 4')
    expect(visible).toContain('Query embedding')
    expect(visible).toContain('embedded your query into 4 dimensions before searching')
    expect(visible).toContain('Query embedded with the configured model.')
    expect(visible).toContain('FAISS distance is converted to a 0–1 score with 1 ÷ (1 + distance)')
    expect(visible).toContain('FAISS vector search')
    expect(visible).not.toContain('embed-model-secret')
    expect(visible).not.toContain('doc-config-1')
  })

  it('explains every score formula by backend and technique', () => {
    expect(scoreExplanation(retrievalResponse())).toContain('raw ÷ (raw + 1)')
    expect(
      scoreExplanation(
        retrievalResponse({
          source: 'uploads',
          technique: 'basic',
          backend: 'uploads-semantic',
        }),
      ),
    ).toContain('cosine similarities')
    expect(
      scoreExplanation(
        retrievalResponse({
          source: 'uploads',
          technique: 'basic',
          backend: 'pgvector-upload',
        }),
      ),
    ).toContain('not shared keywords')
    expect(
      scoreExplanation(
        retrievalResponse({
          source: 'configured',
          technique: 'basic',
          backend: 'bm25',
        }),
      ),
    ).toContain('BM25 keyword scores normalized to 0–1')
    expect(
      scoreExplanation(
        retrievalResponse({ technique: 'hybrid', backend: 'hybrid' }),
      ),
    ).toContain('100 ÷ (60 + rank), capped at 1')
    expect(
      scoreExplanation(
        retrievalResponse({ technique: 'rerank', backend: 'reranked' }),
      ),
    ).toContain('0.45 × content-word overlap')
    expect(
      scoreExplanation(
        retrievalResponse({ technique: 'decompose', backend: 'decomposed' }),
      ),
    ).toContain('0.15 × previous score')
    expect(
      scoreExplanation(
        retrievalResponse({ technique: 'advanced', backend: 'advanced' }),
      ),
    ).toContain('Advanced pipeline scores combine query rewrite, decomposition, lexical rerank, and hybrid fusion')
    expect(
      scoreExplanation(
        retrievalResponse({ source: 'configured', backend: 'faiss' }),
      ),
    ).toContain('1 ÷ (1 + distance)')
    expect(
      scoreExplanation(
        retrievalResponse({ source: 'configured', backend: 'pgvector' }),
      ),
    ).toContain('vector similarity scores from pgvector')
    expect(
      scoreExplanation(
        retrievalResponse({
          source: 'configured',
          backend: 'mystery',
          score_summary: {
            top: 0.5,
            min: 0.1,
            max: 0.5,
            interpretation: 'Custom backend interpretation.',
          },
        }),
      ),
    ).toBe('Custom backend interpretation.')
    expect(
      scoreExplanation(
        retrievalResponse({ source: 'configured', backend: 'mystery' }),
      ),
    ).toBe('Scores come from the active backend and are only comparable within one run.')
  })
})

const DOCUMENT_DETAIL: StudioDocumentDetail = {
  available: true,
  document: { document_id: 'doc-secret-1' },
  original: {
    filename: 'vpn-guide.md',
    source_type: 'markdown',
    size_bytes: 2048,
    version: 'v3-secret',
    checksum: 'checksum-secret',
    tenant_id: 'tenant-secret',
    acl_tags: ['acl-secret'],
    path_available: true,
  },
  extracted: {
    source_type: 'markdown',
    block_count: 2,
    total_chars: 200,
    token_estimate: 50,
  },
  normalization: {
    applied: true,
    original_bytes: 2048,
    structured_chars: 200,
    removed_pdf_lines: null,
    page_diagnostics: false,
    original_sample: 'original-sample-secret',
    note: 'Unicode and whitespace normalized.',
  },
  structure: {
    section_count: 2,
    sections: ['Install', 'Reset VPN'],
    page_count: 1,
    pages: [1],
  },
  blocks: [
    {
      index: 0,
      page: 1,
      section: 'Install',
      char_count: 100,
      token_estimate: 25,
      text: 'Install the client from the portal.',
      text_truncated: false,
    },
    {
      index: 1,
      page: 1,
      section: 'Reset VPN',
      char_count: 100,
      token_estimate: 25,
      text: 'Open Settings and choose Reset VPN.',
      text_truncated: false,
    },
  ],
  block_count: 2,
  blocks_truncated: false,
  text_limit: 1200,
  chunks: [
    {
      chunk_id: 'chunk-secret-1',
      ordinal: 1,
      page: 1,
      section: 'Reset VPN',
      char_count: 120,
      token_estimate: 30,
      content:
        'To reset the VPN client, open Settings and choose Reset. Then sign in again with your corporate account.',
      content_truncated: false,
      metadata: {
        overlap_with_previous: 20,
        char_start: 100,
        secret_chunk_key: 'chunk-meta-secret',
      },
    },
    {
      chunk_id: 'chunk-secret-2',
      ordinal: 2,
      page: 1,
      section: 'Install',
      char_count: 80,
      token_estimate: 20,
      content: 'Install the client from the portal.',
      content_truncated: false,
      metadata: { overlap_with_previous: 0, char_start: 220 },
    },
  ],
  chunk_count: 2,
  chunks_truncated: false,
  lifecycle: [
    {
      stage: 'received',
      status: 'completed',
      started_at: '2026-01-01T00:00:00Z',
      ended_at: '2026-01-01T00:00:00Z',
      duration_ms: 1,
      detail: '',
      warnings: [],
      error: null,
    },
    {
      stage: 'parsed',
      status: 'completed',
      started_at: null,
      ended_at: null,
      duration_ms: 5,
      detail: '',
      warnings: [],
      error: null,
    },
    {
      stage: 'chunked',
      status: 'completed',
      started_at: null,
      ended_at: null,
      duration_ms: 4,
      detail: '',
      warnings: [],
      error: null,
    },
    {
      stage: 'stored',
      status: 'completed',
      started_at: null,
      ended_at: null,
      duration_ms: 1,
      detail: '',
      warnings: [],
      error: null,
    },
    {
      stage: 'embedded',
      status: 'skipped',
      started_at: null,
      ended_at: null,
      duration_ms: null,
      detail: '',
      warnings: [],
      error: null,
      reason: 'Uploads are not embedded during upload.',
    },
    {
      stage: 'indexed',
      status: 'skipped',
      started_at: null,
      ended_at: null,
      duration_ms: null,
      detail: '',
      warnings: [],
      error: null,
      reason: 'Uploads are stored as text only.',
    },
  ],
  embedding: {
    status: 'not_run',
    provider: null,
    model: null,
    dimensions: null,
    reason:
      'No embedding was generated during upload. Uploaded chunks are searched with BM25 keyword matching only and were not written to FAISS or pgvector.',
  },
  indexing: {
    status: 'not_indexed',
    backend: 'uploads-bm25',
    vector_store: 'none',
    indexed_at: '2026-01-01T00:00:00Z',
    reason: 'Uploaded chunks stay lexical in this session.',
  },
  durations: { parse_ms: 5, chunk_ms: 4, total_ms: 12 },
  pdf_pages: [
    {
      page: 1,
      section: 'Install',
      raw_line_count: 10,
      kept_line_count: 8,
      removed_line_count: 2,
      removed_lines: ['Page 1'],
      raw_chars: 500,
      cleaned_chars: 450,
      text: 'cleaned text',
      text_truncated: false,
    },
  ],
  pdf_pages_truncated: false,
  pdf_error: '',
  process_local: true,
  note: 'Process-local test note.',
}

describe('RagDocumentInspector', () => {
  it('renders an extraction-only preview without chunks or lifecycle data', () => {
    const html = renderToStaticMarkup(
      createElement(DocumentDetail, { detail: DOCUMENT_DETAIL }),
    )
    const visible = visibleText(html)

    expect(visible).toContain('Extracted text')
    expect(visible).toContain('vpn-guide.md')
    expect(visible).toContain('Markdown · 1 page(s) · 200 characters extracted')
    expect(visible).toContain('Extraction only')
    expect(visible).toContain('Install the client from the portal.')
    expect(visible).toContain('Open Settings and choose Reset VPN.')
    expect(visible).toContain('Install')
    expect(visible).toContain('Page 1')

    expect(visible).not.toContain('Saved during upload')
    expect(visible).not.toContain('2 stored chunk(s)')
    expect(visible).not.toContain('Ingestion steps')
    expect(visible).not.toContain('Received file')
    expect(visible).not.toContain('Keyword search only')
    expect(visible).not.toContain('Not embedded')
    expect(visible).not.toContain('To reset the VPN client')
    expect(html).not.toContain('Technical document details')
    expect(html).not.toContain('chunk-secret-1')
    expect(html).not.toContain('chunk-meta-secret')
  })

  it('renders the loading shell before the document arrives', () => {
    const html = renderToStaticMarkup(
      createElement(RagDocumentInspector, { documentId: 'doc-secret-1' }),
    )
    expect(html).toContain('Extracted text preview')
    expect(html).toContain('Loading extracted text…')
  })
})

const EVALUATION_REPORT: StudioEvaluationReport = {
  available: true,
  gold_version: 'gold-v2-secret',
  k: 4,
  evidence: 'offline-local',
  live: false,
  measured: {
    duration_ms: 120,
    timestamp: '2026-01-01T00:00:00Z',
    source: 'local-evaluator',
    k: 4,
  },
  retrieval: {
    cases: 5,
    k: 4,
    metrics: { recall_at_k: 0.9, mrr: 0.85 },
    per_case: [{ id: 'case-secret-1', question: 'How to install?' }],
  },
  answers: {
    cases: 3,
    metrics: { expected_term_coverage: 0.8 },
    hallucination_risk: { low: 2, medium: 1, high: 0 },
    per_case: [{ id: 'case-secret-2', question: 'Reset VPN?' }],
  },
  release_gate: {
    passed: true,
    checks: { recall_threshold: true, gate_check_secret: true },
  },
  contamination: {
    dataset_items: 10,
    corpus_items: 50,
    overlap: ['secret-overlap-chunk'],
    contaminated: false,
    overlap_ratio: 0,
  },
  note: 'Evaluation note secret.',
}

describe('Evaluation ReportView', () => {
  it('shows friendly status cards and hides raw metadata in details', () => {
    const html = renderToStaticMarkup(
      createElement(ReportView, { report: EVALUATION_REPORT }),
    )
    const visible = visibleText(html)

    expect(visible).toContain('Release gate')
    expect(visible).toContain('Passed')
    expect(visible).toContain('All required quality checks passed for this evaluation.')
    expect(visible).toContain('Dataset overlap')
    expect(visible).toContain('No overlap')
    expect(visible).toContain('Evaluation questions are separate from the local corpus')
    expect(visible).toContain('Retrieval quality')
    expect(visible).toContain('Did we find the right passages?')
    expect(visible).toContain('Measured across 5 case(s) looking at the top 4 result(s) per question.')
    expect(visible).toContain('Answer quality')
    expect(visible).toContain('Did the answer match what was expected?')
    expect(visible).toContain('Measured across 3 answer case(s).')

    expect(visible).not.toContain('gold-v2-secret')
    expect(visible).not.toContain('2026-01-01T00:00:00Z')
    expect(visible).not.toContain('local-evaluator')
    expect(visible).not.toContain('case-secret-1')
    expect(visible).not.toContain('case-secret-2')
    expect(visible).not.toContain('secret-overlap-chunk')
    expect(visible).not.toContain('gate_check_secret')
    expect(visible).not.toContain('Evaluation note secret.')

    expect(html).toContain('Technical details: report settings and measured run')
    expect(html).toContain('Technical details: hallucination risk breakdown')
    expect(html).toContain('Technical details: release gate checks')
    expect(html).toContain('Technical details: dataset overlap report')
    expect(html).toContain('Per-case retrieval results')
    expect(html).toContain('Per-case answer results')
    expect(html).toContain('gold-v2-secret')
  })

  it('renders unavailable and failed-gate reports honestly', () => {
    const unavailable = renderToStaticMarkup(
      createElement(ReportView, {
        report: {
          available: false,
          reason: 'Evaluation services are not configured.',
        },
      }),
    )
    expect(visibleText(unavailable)).toContain('Evaluation report unavailable')
    expect(visibleText(unavailable)).toContain('Evaluation services are not configured.')

    const failed = renderToStaticMarkup(
      createElement(ReportView, {
        report: {
          ...EVALUATION_REPORT,
          release_gate: {
            passed: false,
            checks: { recall_threshold: false },
          },
        },
      }),
    )
    expect(visibleText(failed)).toContain('Failed')
    expect(visibleText(failed)).toContain('One or more quality checks did not pass yet.')
  })
})
