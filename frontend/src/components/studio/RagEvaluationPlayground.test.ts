import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import type {
  RagEvaluationBenchmark,
  RagEvaluationCaseResult,
  RagEvaluationResult,
  RagEvaluationStage,
} from '../../api/playground'
import RagEvaluationPlayground from './RagEvaluationPlayground'
import RagEvaluationResultView from './RagEvaluationResultView'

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

function stage(
  id: string,
  name: string,
  purpose: string,
  output: Record<string, unknown>,
): RagEvaluationStage {
  return {
    id,
    name,
    purpose,
    status: 'completed',
    duration_ms: 0.5,
    input: { stage: id },
    processing: { operation: `${name} processing` },
    output,
  }
}

const SINGLE_CASE: RagEvaluationCaseResult = {
  query: 'What are the benefits of hybrid search?',
  top_k: 3,
  expected_documents: [
    {
      label: 'Hybrid Search Overview',
      document_id: 'doc-hybrid',
      matched_to_corpus: true,
      title: 'Hybrid Search Overview',
    },
    {
      label: 'BM25 and Dense Retrieval Comparison',
      document_id: 'doc-bm25',
      matched_to_corpus: true,
      title: 'BM25 and Dense Retrieval Comparison',
    },
  ],
  expected_document_ids: ['doc-hybrid', 'doc-bm25'],
  retrieved: [
    {
      rank: 1,
      chunk_id: 'doc-hybrid#chunk-1',
      document_id: 'doc-hybrid',
      title: 'Hybrid Search Overview',
      filename: 'hybrid-search-overview.md',
      section: 'Document',
      page: null,
      score: 0.7609,
      snippet: 'Hybrid search combines sparse lexical retrieval with dense retrieval.',
      relevant: true,
      backend: 'sample-corpus',
    },
    {
      rank: 2,
      chunk_id: 'doc-other#chunk-1',
      document_id: 'doc-other',
      title: 'Dense Retrieval Basics',
      filename: 'dense-retrieval-basics.md',
      section: 'Document',
      page: null,
      score: 0.51,
      snippet: 'Dense retrieval maps queries and passages into embeddings.',
      relevant: false,
      backend: 'sample-corpus',
    },
    {
      rank: 3,
      chunk_id: 'doc-bm25#chunk-1',
      document_id: 'doc-bm25',
      title: 'BM25 and Dense Retrieval Comparison',
      filename: 'bm25-dense-comparison.md',
      section: 'Document',
      page: null,
      score: 0.4982,
      snippet: 'BM25 is a sparse lexical ranking function.',
      relevant: true,
      backend: 'sample-corpus',
    },
  ],
  retrieved_ids: ['doc-hybrid', 'doc-other', 'doc-bm25'],
  retrieved_count: 3,
  gold_set: {
    rows: [
      {
        label: 'Hybrid Search Overview',
        document_id: 'doc-hybrid',
        matched_to_corpus: true,
        title: 'Hybrid Search Overview',
        found: true,
        retrieved_rank: 1,
      },
      {
        label: 'BM25 and Dense Retrieval Comparison',
        document_id: 'doc-bm25',
        matched_to_corpus: true,
        title: 'BM25 and Dense Retrieval Comparison',
        found: true,
        retrieved_rank: 3,
      },
    ],
    found_count: 2,
    missing_count: 0,
    found: [],
    missing: [],
    expected_count: 2,
  },
  metrics: {
    recall_at_k: 1,
    mrr: 1,
    ndcg_at_k: 0.9197,
    precision_at_k: 0.6667,
    k: 3,
  },
  summaries: {
    recall_at_k: 'Found 2 of 2 expected relevant document(s) in the top 3.',
    mrr: 'The first relevant document appeared at rank 1.',
    ndcg_at_k: 'Ranking quality is 0.9197: relevant documents placed higher produce a score closer to 1.0.',
  },
  calculations: {
    recall_at_k: {
      formula: '|relevant ∩ retrieved@K| / |relevant|',
      substitution: '2 / 2 = 1.0',
      value: 1,
    },
    mrr: {
      formula: '1 / rank of first relevant document',
      substitution: '1 / 1 = 1.0',
      value: 1,
    },
    ndcg_at_k: {
      formula: 'DCG@K / IDCG@K, DCG = Σ (2^rel - 1) / log2(rank + 1)',
      substitution: '1.1309 / 1.6309 = 0.9197',
      value: 0.9197,
    },
  },
  case_report: { cases: 1, k: 3, metrics: {}, per_case: [] },
}

const SINGLE_STAGES = [
  stage('user_query', 'User Query', 'Capture the query and Gold Set.', {
    mode: 'single',
    query: SINGLE_CASE.query,
    top_k: 3,
  }),
  stage('knowledge_base_retrieval', 'Knowledge Base Retrieval', 'Run BM25 retrieval.', {
    total_retrieved: 3,
    per_query: [{ query: SINGLE_CASE.query, retrieved_count: 3 }],
  }),
  stage('ranked_documents', 'Ranked Documents', 'Present ranked documents.', {
    cases: [{ query: SINGLE_CASE.query, retrieved: SINGLE_CASE.retrieved }],
  }),
  stage('gold_set_comparison', 'Gold Set Comparison', 'Compare Gold Set.', {
    cases: [
      {
        query: SINGLE_CASE.query,
        expected_count: 2,
        found_count: 2,
        missing_count: 0,
      },
    ],
  }),
  stage('metric_calculation', 'Metric Calculation', 'Calculate metrics.', {
    aggregate: {
      average_recall_at_k: 1,
      average_mrr: 1,
      average_ndcg_at_k: 0.9197,
    },
    per_query_metrics: [{ query: SINGLE_CASE.query, metrics: SINGLE_CASE.metrics }],
  }),
  stage('evaluation_results', 'Evaluation Results', 'Present results.', {
    metrics: SINGLE_CASE.metrics,
    cases_evaluated: 1,
  }),
]

const SINGLE_RESULT: RagEvaluationResult = {
  mode: 'single',
  query: SINGLE_CASE.query,
  top_k: 3,
  knowledge_base: {
    source: 'builtin_sample',
    synthetic: true,
    document_count: 5,
    documents: [
      {
        id: 'doc-hybrid',
        title: 'Hybrid Search Overview',
        filename: 'hybrid-search-overview.md',
        synthetic: true,
      },
    ],
  },
  single: SINGLE_CASE,
  benchmark: null,
  pipeline: {
    stage_order: SINGLE_STAGES.map((item) => item.id),
    stages: SINGLE_STAGES,
  },
  label: 'Actual retrieval evaluation.',
}

const BENCHMARK_RESULT: RagEvaluationResult = {
  ...SINGLE_RESULT,
  mode: 'benchmark',
  single: null,
  benchmark: {
    mode: 'benchmark',
    test_query_count: 2,
    successful_evaluations: 2,
    queries_with_relevant_hits: 2,
    k: 3,
    dataset_source: 'builtin_benchmark_dataset',
    average_metrics: {
      average_recall_at_k: 0.75,
      average_mrr: 0.6667,
      average_ndcg_at_k: 0.6533,
      average_precision_at_k: 0.5,
    },
    cases: [
      {
        ...SINGLE_CASE,
        query: 'What are the benefits of hybrid search?',
        gold_set: {
          ...SINGLE_CASE.gold_set,
          missing_count: 0,
        },
      },
      {
        ...SINGLE_CASE,
        query: 'How is retrieval quality evaluated?',
        metrics: {
          recall_at_k: 0.5,
          mrr: 0.3333,
          ndcg_at_k: 0.3066,
          precision_at_k: 0.3333,
          k: 3,
        },
        gold_set: {
          ...SINGLE_CASE.gold_set,
          rows: [
            {
              label: 'Retrieval Evaluation Metrics Guide',
              document_id: 'doc-metrics',
              matched_to_corpus: true,
              title: 'Retrieval Evaluation Metrics Guide',
              found: false,
              retrieved_rank: null,
            },
          ],
          found_count: 0,
          missing_count: 1,
          missing: [
            {
              label: 'Retrieval Evaluation Metrics Guide',
              document_id: 'doc-metrics',
              matched_to_corpus: true,
              title: 'Retrieval Evaluation Metrics Guide',
              found: false,
              retrieved_rank: null,
            },
          ],
          expected_count: 1,
        },
      },
    ],
    comparison_note: 'Compare with previous run.',
  },
  pipeline: {
    stage_order: SINGLE_STAGES.map((item) => item.id),
    stages: SINGLE_STAGES.map((item) =>
      item.id === 'user_query'
        ? { ...item, output: { mode: 'benchmark', query_count: 2, top_k: 3 } }
        : item,
    ),
  },
}

const PREVIOUS_BENCHMARK: RagEvaluationBenchmark = {
  ...BENCHMARK_RESULT.benchmark!,
  average_metrics: {
    average_recall_at_k: 0.5,
    average_mrr: 0.5,
    average_ndcg_at_k: 0.5,
    average_precision_at_k: 0.5,
  },
}

describe('RagEvaluationPlayground', () => {
  it('renders query input, sample queries, Gold Set defaults, and mode tabs', () => {
    const html = renderToStaticMarkup(createElement(RagEvaluationPlayground))
    const visible = visibleText(html)
    expect(visible).toContain('RAG Evaluation Playground')
    expect(visible).toContain('Single Query')
    expect(visible).toContain('Benchmark')
    expect(visible).toContain('What are the benefits of hybrid search?')
    expect(visible).toContain('Hybrid Search Overview')
    expect(visible).toContain('BM25 and Dense Retrieval Comparison')
    expect(visible).toContain('Reciprocal Rank Fusion Explained')
    expect(visible).toContain('Expected relevant documents (Gold Set)')
    expect(visible).toContain('Top-K results')
    expect(visible).toContain('Knowledge base')
    expect(visible).toContain('Built-in sample knowledge base (5 documents)')
    expect(visible).toContain('Run Evaluation')
    expect(visible).toContain('Reset')
    expect(visible).toContain('Auto-run stages')
    expect(visible).not.toContain('Execution Pipeline')
    expect(visible).not.toContain('Recall@K 1.0000')
  })
})

describe('RagEvaluationResultView', () => {
  it('renders the six-stage pipeline with concise stage summaries and progressive disclosure', () => {
    const html = renderToStaticMarkup(
      createElement(RagEvaluationResultView, {
        result: SINGLE_RESULT,
        trace: [],
        warnings: [],
        revealedCount: 6,
        activeStageId: 'knowledge_base_retrieval',
        onSelectStage: () => undefined,
        onRevealNext: () => undefined,
        autoRun: true,
        previousBenchmark: null,
      }),
    )
    const visible = visibleText(html)
    expect(visible).toContain('6 of 6 stages revealed')
    expect(visible).toContain('Complete')
    for (const item of SINGLE_STAGES) {
      expect(visible).toContain(item.name)
    }
    expect(visible).toContain('What is happening')
    expect(visible).toContain('Why')
    expect(visible).toContain('Output')
    expect(visible).toContain('View Technical Details')
    expect(html).toContain('aria-current="step"')
    expect(visible.match(/What is happening/g) ?? []).toHaveLength(1)
    expect(visible).toContain('Evaluation Results')
    expect(visible).toContain('Recall@K')
    expect(visible).toContain('MRR')
    expect(visible).toContain('nDCG@K')
  })


  it('renders single-query metrics with summaries, expansion, ranking, and Gold Set', () => {
    const html = renderToStaticMarkup(
      createElement(RagEvaluationResultView, {
        result: SINGLE_RESULT,
        trace: [],
        warnings: [],
        revealedCount: 6,
        activeStageId: 'metric_calculation',
        onSelectStage: () => undefined,
        onRevealNext: () => undefined,
        autoRun: true,
        previousBenchmark: null,
      }),
    )
    const visible = visibleText(html)
    expect(visible).toContain('1.0000')
    expect(visible).toContain('0.9197')
    expect(visible).toContain(
      'Found 2 of 2 expected relevant document(s) in the top 3.',
    )
    expect(visible).toContain('The first relevant document appeared at rank 1.')
    expect(visible).toContain('How this was calculated')
    expect(visible).toContain('2 / 2 = 1.0')
    expect(visible).toContain('Hybrid Search Overview')
    expect(visible).toContain('Relevant')
    expect(visible).toContain('Not relevant')
    expect(visible).toContain('Gold Set Comparison')
    expect(visible).toContain('Found at rank #1')
    expect(visible).toContain('Found at rank #3')
    expect(visible).toContain('Dense Retrieval Basics')
  })

  it('renders benchmark aggregates, per-query cases, missing Gold Set docs, and run comparison', () => {
    const visible = visibleText(
      renderToStaticMarkup(
        createElement(RagEvaluationResultView, {
          result: BENCHMARK_RESULT,
          trace: [],
          warnings: [],
          revealedCount: 6,
          activeStageId: 'evaluation_results',
          onSelectStage: () => undefined,
          onRevealNext: () => undefined,
          autoRun: true,
          previousBenchmark: PREVIOUS_BENCHMARK,
        }),
      ),
    )
    expect(visible).toContain('Retrieval Benchmark')
    expect(visible).toContain('Test queries')
    expect(visible).toContain('Successful evaluations')
    expect(visible).toContain('Average Recall@K')
    expect(visible).toContain('0.7500')
    expect(visible).toContain('Average MRR')
    expect(visible).toContain('0.6667')
    expect(visible).toContain('Average nDCG@K')
    expect(visible).toContain('0.6533')
    expect(visible).toContain('Comparison with previous benchmark run')
    expect(visible).toContain('+0.2500 vs previous run')
    expect(visible).toContain('Test Queries')
    expect(visible).toContain('How is retrieval quality evaluated?')
    expect(visible).toContain('Missing expected:')
    expect(visible).toContain('Retrieval Evaluation Metrics Guide')
    expect(visible).toContain('View calculations and technical details')
  })

  it('hides metric results until all stages are revealed and supports manual Next Stage', () => {
    const visible = visibleText(
      renderToStaticMarkup(
        createElement(RagEvaluationResultView, {
          result: SINGLE_RESULT,
          trace: [],
          warnings: [],
          revealedCount: 2,
          activeStageId: 'query_analysis',
          onSelectStage: () => undefined,
          onRevealNext: () => undefined,
          autoRun: false,
          previousBenchmark: null,
        }),
      ),
    )
    expect(visible).toContain('2 of 6 stages revealed')
    expect(visible).toContain('Use Next Stage to continue.')
    expect(visible).toContain('Next Stage')
    expect(visible).not.toContain('Retrieved & Ranked Documents')
  })
})


describe('RAG Evaluation relevance and Gold Set diagnostics', () => {
  it('shows why documents are relevant and distinguishes unmatched from not retrieved', () => {
    const caseResult: RagEvaluationCaseResult = {
      ...SINGLE_CASE,
      retrieved: [
        {
          ...SINGLE_CASE.retrieved[0],
          relevant: false,
          relevance_reason: 'Not listed in the Gold Set.',
        },
      ],
      gold_set: {
        rows: [
          {
            label: 'Uploaded HR Policy',
            document_id: 'doc-hr',
            matched_to_corpus: true,
            title: 'Uploaded HR Policy',
            filename: 'hr-policy.pdf',
            found: false,
            retrieved_rank: null,
            status: 'not_retrieved',
            status_label: 'Not retrieved in Top-K',
            match_explanation: 'Matched by exact filename.',
            missing_reason: '“Uploaded HR Policy” exists in the selected knowledge base but is not in the top 3 retrieved results.',
          },
          {
            label: 'Stale Sample Title',
            document_id: 'gold:Stale Sample Title',
            matched_to_corpus: false,
            title: 'Stale Sample Title',
            found: false,
            retrieved_rank: null,
            status: 'unmatched',
            status_label: 'Unmatched Gold Set reference',
            match_explanation: 'No document in the selected knowledge base matches this reference by document id, filename, title, or normalized filename/title.',
          },
        ],
        found_count: 0,
        missing_count: 1,
        unmatched_count: 1,
        ambiguous_count: 0,
        found: [],
        missing: [],
        unmatched: [],
        expected_count: 2,
        note: 'Gold Set relevance is explicit.',
      },
      zero_score_explanation: 'None of the 1 Gold Set reference(s) match the selected knowledge base. Select expected documents from the uploaded documents or use exact filenames/titles.',
    }
    const result: RagEvaluationResult = {
      ...SINGLE_RESULT,
      single: caseResult,
    }
    const visible = visibleText(
      renderToStaticMarkup(
        createElement(RagEvaluationResultView, {
          result,
          trace: [],
          warnings: [],
          revealedCount: 6,
          activeStageId: 'metric_calculation',
          onSelectStage: () => undefined,
          onRevealNext: () => undefined,
          autoRun: true,
          previousBenchmark: null,
        }),
      ),
    )
    expect(visible).toContain('Not relevant')
    expect(visible).toContain('Why: Not listed in the Gold Set.')
    expect(visible).toContain('Why the score is 0:')
    expect(visible).toContain('match the selected knowledge base')
    expect(visible).toContain('matched but not retrieved')
    expect(visible).toContain('unmatched Gold Set reference(s)')
    expect(visible).toContain('Not retrieved in Top-K')
    expect(visible).toContain('Unmatched Gold Set reference')
    expect(visible).toContain('hr-policy.pdf')
    expect(visible).toContain('Stale Sample Title')
    expect(visible).not.toContain('Found at rank #')
  })
})
