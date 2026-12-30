export interface RagEvaluationSample {
  id: string
  label: string
  query: string
  expectedDocuments: string[]
}

export const RAG_EVALUATION_SAMPLES: RagEvaluationSample[] = [
  {
    id: 'hybrid-search-benefits',
    label: 'Benefits of hybrid search',
    query: 'What are the benefits of hybrid search?',
    expectedDocuments: [
      'Hybrid Search Overview',
      'BM25 and Dense Retrieval Comparison',
      'Reciprocal Rank Fusion Explained',
    ],
  },
  {
    id: 'bm25-vs-dense',
    label: 'BM25 vs dense retrieval',
    query: 'How does BM25 compare with dense retrieval?',
    expectedDocuments: [
      'BM25 and Dense Retrieval Comparison',
      'Hybrid Search Overview',
    ],
  },
  {
    id: 'rrf',
    label: 'Reciprocal rank fusion',
    query: 'Explain reciprocal rank fusion',
    expectedDocuments: ['Reciprocal Rank Fusion Explained'],
  },
  {
    id: 'retrieval-quality',
    label: 'Retrieval quality evaluation',
    query: 'How is retrieval quality evaluated?',
    expectedDocuments: [
      'Retrieval Evaluation Metrics Guide',
      'Hybrid Search Overview',
    ],
  },
]

export const DEFAULT_RAG_EVALUATION_SAMPLE = RAG_EVALUATION_SAMPLES[0]
