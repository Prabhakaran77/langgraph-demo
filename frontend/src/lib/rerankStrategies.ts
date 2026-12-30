import type { PlaygroundRerankStrategyInfo } from '../api/playground'

export const DEFAULT_RERANK_STRATEGIES: PlaygroundRerankStrategyInfo[] = [
  {
    id: 'lexical',
    label: 'Lexical Reranking',
    description:
      'Uses keyword and text overlap to estimate query-document relevance.',
    how_it_works:
      'Compares query terms with document content and related metadata, then calculates a relevance score.',
    requirement: 'No external model required.',
    best_for: 'Fast, lightweight reranking.',
    available: true,
    status: 'Ready',
    model: 'lexical-overlap-v1',
    missing: [],
    setup_instructions: [],
  },
  {
    id: 'cross_encoder',
    label: 'Cross-Encoder Reranking',
    description:
      'Uses a neural model to evaluate the query and each document together.',
    how_it_works:
      "Scores each query-document pair and orders documents based on the model's relevance scores.",
    requirement: 'Configured Cross-Encoder model and required dependencies.',
    best_for: 'More semantic relevance evaluation.',
    available: false,
    status: 'Not configured',
    model: 'cross-encoder/ms-marco-MiniLM-L-6-v2',
    missing: [],
    setup_instructions: [],
  },
  {
    id: 'llm',
    label: 'LLM Reranking',
    description: 'Uses an LLM to assess and reorder retrieved documents.',
    how_it_works:
      'Provides the query and retrieved candidates to the LLM and obtains a relevance-based ordering.',
    requirement: 'Configured LLM provider, API credentials and model.',
    best_for: 'Flexible relevance evaluation using language understanding.',
    available: false,
    status: 'Not configured',
    model: 'gemini-3.1-flash-lite',
    missing: [],
    setup_instructions: [],
  },
]

export function findRerankStrategy(
  strategies: PlaygroundRerankStrategyInfo[],
  id: string,
): PlaygroundRerankStrategyInfo {
  return (
    strategies.find((item) => item.id === id) ??
    DEFAULT_RERANK_STRATEGIES.find((item) => item.id === id) ??
    DEFAULT_RERANK_STRATEGIES[0]
  )
}
