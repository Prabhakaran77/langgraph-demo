import type { StudioRerankSummary } from '../../api/studio'

export type RerankComparisonData = Partial<StudioRerankSummary>

export interface RerankStatus {
  label: string
  tone: 'ok' | 'warn' | 'info' | 'muted'
  genuineCrossEncoder: boolean
  fallbackUsed: boolean
}

export function rerankStatus(rerank: RerankComparisonData): RerankStatus {
  const strategy = String(rerank.strategy || '').toLowerCase()
  const reranker = String(rerank.reranker || '').toLowerCase()
  const fallbackUsed = Boolean(rerank.fallback_used)
  const proxy = Boolean(rerank.proxy)
  const lexicalReranker = reranker.includes('lexical')
  const crossEncoderRequested = strategy === 'cross_encoder'
  if (crossEncoderRequested && !fallbackUsed && !proxy && !lexicalReranker) {
    return {
      label: 'Genuine Cross-Encoder execution',
      tone: 'ok',
      genuineCrossEncoder: true,
      fallbackUsed: false,
    }
  }
  if (
    crossEncoderRequested &&
    (fallbackUsed || proxy || lexicalReranker)
  ) {
    return {
      label: 'Lexical fallback (Cross-Encoder requested)',
      tone: 'warn',
      genuineCrossEncoder: false,
      fallbackUsed: true,
    }
  }
  if (fallbackUsed || proxy) {
    return {
      label:
        strategy === 'llm'
          ? 'LLM fallback to lexical reranker'
          : 'Lexical fallback',
      tone: 'warn',
      genuineCrossEncoder: false,
      fallbackUsed: true,
    }
  }
  if (strategy === 'llm') {
    return {
      label: 'LLM reranker',
      tone: 'info',
      genuineCrossEncoder: false,
      fallbackUsed: false,
    }
  }
  if (strategy === 'lexical') {
    return {
      label: 'Lexical proxy (not a neural Cross-Encoder)',
      tone: 'info',
      genuineCrossEncoder: false,
      fallbackUsed: false,
    }
  }
  return {
    label: 'Custom reranker',
    tone: 'info',
    genuineCrossEncoder: false,
    fallbackUsed: false,
  }
}
