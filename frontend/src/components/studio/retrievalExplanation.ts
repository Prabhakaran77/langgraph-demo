import type { StudioRetrievalResponse } from '../../api/studio'

export function scoreExplanation(result: StudioRetrievalResponse): string {
  const backend = (result.backend || result.query_processing?.backend || '').toLowerCase()
  const technique = result.query_processing?.technique || result.technique
  if (backend.includes('semantic') || backend === 'pgvector-upload') {
    return 'Scores are cosine similarities between the query embedding and stored chunk embeddings from the same model. Higher values mean closer meaning, not shared keywords. Compare scores only within this run.'
  }
  if (technique === 'basic' && result.source === 'uploads') {
    return 'Scores are BM25 keyword scores normalized to 0–1 with raw ÷ (raw + 1). They measure term matching, not meaning. Compare scores only within this run.'
  }
  if (backend.includes('bm25')) {
    return 'Scores are BM25 keyword scores normalized to 0–1 with raw ÷ (raw + 1). They measure term matching, not meaning. Compare scores only within this run.'
  }
  if (backend === 'hybrid') {
    return 'Hybrid scores come from reciprocal-rank fusion: each ranked list contributes 100 ÷ (60 + rank), capped at 1. A chunk ranked highly by both lists rises to the top.'
  }
  if (backend === 'reranked' || backend === 'decomposed') {
    const rerank = result.rerank
    if (rerank?.fallback_used) {
      return 'The requested reranker was unavailable or failed, so the deterministic lexical fallback ran. Fallback score = 0.45 × content-word overlap + 0.25 × title overlap + 0.15 × section overlap + 0.15 × previous score.'
    }
    if (rerank?.strategy === 'cross_encoder' && !rerank.proxy) {
      return 'A neural cross-encoder scored each query–passage pair jointly. Scores are model outputs (higher is more relevant) and are only comparable within this run.'
    }
    return 'Rerank score = 0.45 × content-word overlap + 0.25 × title overlap + 0.15 × section overlap + 0.15 × previous score. This is the deterministic lexical proxy, not a neural cross-encoder.'
  }
  if (backend === 'advanced') {
    return 'Advanced pipeline scores combine query rewrite, decomposition, lexical rerank, and hybrid fusion (when a corpus exists). Scores are only comparable within this run.'
  }
  if (backend === 'faiss') {
    return 'FAISS distance is converted to a 0–1 score with 1 ÷ (1 + distance): closer vectors score higher.'
  }
  if (backend === 'pgvector') {
    return 'These are vector similarity scores from pgvector using the active distance metric.'
  }
  return (
    result.score_summary?.interpretation ||
    'Scores come from the active backend and are only comparable within one run.'
  )
}
