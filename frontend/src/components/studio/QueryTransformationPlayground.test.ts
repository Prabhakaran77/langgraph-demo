import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import type {
  PlaygroundTraceStep,
  QueryTransformationResult,
  QueryTransformationStage,
} from '../../api/playground'
import { QUERY_TRANSFORMATION_SAMPLES } from '../../lib/queryTransformationSamples'
import QueryTransformationPlayground from './QueryTransformationPlayground'
import QueryTransformationResultView from './QueryTransformationResultView'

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
  index: number,
  status = 'completed',
): QueryTransformationStage {
  return {
    id,
    name,
    purpose: `Purpose of ${name}.`,
    status,
    duration_ms: index * 0.25 + 0.1,
    input: { stage_input: index },
    processing: { stage_processing: index },
    output: { stage_output: index },
  }
}

const STAGES: QueryTransformationStage[] = [
  stage('user_query', 'User Query', 0),
  stage('query_analysis', 'Query Analysis', 1),
  stage('query_rewriting', 'Query Rewriting', 2),
  stage('query_decomposition', 'Query Decomposition', 3),
  stage('llm_agent_processing', 'LLM / Agent Processing', 4),
  stage('retrieval_for_each_subquery', 'Retrieval for Each Subquery', 5),
  stage('result_aggregation', 'Result Aggregation', 6),
  stage('final_output', 'Final Output', 7),
]

const RESULT: QueryTransformationResult = {
  query:
    'VPN connect aagala. Password correct-ah irukku, but office network access panna mudiyala.',
  pipeline: {
    stage_order: STAGES.map((item) => item.id),
    stages: STAGES,
  },
  rewriting: {
    before:
      'VPN connect aagala. Password correct-ah irukku, but office network access panna mudiyala.',
    after:
      'vpn virtual private network tunnel connect aagala password credential login correct-ah irukku office access panna mudiyala',
    method: 'support_agent.rag.advanced.rewrite_query',
    llm_used: false,
    why_rewritten:
      'The deterministic rewrite_query() removed punctuation/filler terms and expanded known domain terms with related search terms.',
    terminology_improvements: [
      { term: 'vpn', added_terms: ['virtual', 'private', 'tunnel'] },
      { term: 'password', added_terms: ['credential', 'login'] },
    ],
    removed_raw_tokens: ['but'],
    intent_preserved:
      "Every original content token is kept in its original order; expanded synonyms are appended and never replace the user's terms.",
  },
  decomposition: {
    method:
      'support_agent.rag.advanced.decompose_query + deterministic clause split',
    subquery_count: 3,
    subqueries: [
      {
        index: 1,
        subquery: 'VPN connect aagala',
        search_query: 'vpn virtual private network tunnel connect aagala',
        why_generated:
          'Separated from a compound query at a sentence/contrast boundary so it can be retrieved independently.',
 information_goal:
          'Network connectivity troubleshooting and connection requirements.',
        transformation_status: 'completed',
        retrieval_status: 'completed',
        hit_count: 1,
        retrieval_duration_ms: 0.4,
        hits: [],
      },
      {
        index: 2,
        subquery: 'Password correct-ah irukku',
        search_query: 'password credential login correct-ah irukku',
        why_generated:
          'Separated from a compound query at a sentence/contrast boundary so it can be retrieved independently.',
        information_goal:
          'Authentication, credential validation, and login troubleshooting.',
        transformation_status: 'completed',
        retrieval_status: 'completed',
        hit_count: 0,
        retrieval_duration_ms: 0.2,
        hits: [],
      },
      {
        index: 3,
        subquery: 'office network access panna mudiyala',
        search_query: 'office network access panna mudiyala',
        why_generated:
          'Separated from a compound query at a sentence/contrast boundary so it can be retrieved independently.',
        information_goal:
          'Office network access requirements, permissions, and connectivity.',
        transformation_status: 'completed',
        retrieval_status: 'completed',
        hit_count: 1,
        retrieval_duration_ms: 0.3,
        hits: [],
      },
    ],
  },
  llm_agent: {
    component: 'support_agent.rag.advanced.AgenticRagRouter',
    component_role: 'Deterministic retrieval planner and router',
    llm_call_made: false,
    llm_configuration: {
      configured: true,
      available_models: ['gemini-3.1-flash-lite'],
      llm_call_made: false,
      reason:
        'An LLM model is available in the runtime, but this pipeline uses deterministic code and does not invoke it.',
    },
    structured_input: {
      query:
        'VPN connect aagala. Password correct-ah irukku, but office network access panna mudiyala.',
      history: [],
      graph_enabled: true,
    },
    structured_response: {
      original:
        'VPN connect aagala. Password correct-ah irukku, but office network access panna mudiyala.',
      queries: [
        'VPN connect aagala. Password correct-ah irukku, but office network access panna mudiyala.',
      ],
      rewritten: false,
      decomposed: false,
      use_graph: false,
    },
    prompt_sent: null,
    model_response: null,
    decision:
      'Plan contains 1 query/queries; route each transformed subquery to the authorized BM25 retrieval tool.',
    tools_invoked: ['AgenticRagRouter.plan'],
    tools_planned_next: ['BM25Index.search'],
    error: '',
  },
  retrieval: {
    retrieval_method: 'BM25 (support_agent.rag.advanced.BM25Index)',
    knowledge_source: 'builtin_sample',
    synthetic_sample: true,
    document_count: 2,
    chunk_count: 5,
    top_k_per_subquery: 4,
    per_subquery: [
      {
        index: 1,
        subquery: 'VPN connect aagala',
        search_query: 'vpn virtual private network tunnel connect aagala',
        retrieval_method: 'BM25 (support_agent.rag.advanced.BM25Index)',
        status: 'completed',
        duration_ms: 0.4,
        hit_count: 1,
        hits: [
          {
            rank: 1,
            chunk_id: 'sample-product-handbook#chunk-3',
            document_id: 'sample-product-handbook',
            title: 'Nimbus Notes Product Handbook (synthetic sample)',
            filename: 'sample-product-handbook.md',
            section: 'Troubleshooting sync',
            page: null,
            score: 0.51,
            backend: 'bm25',
            snippet:
              'If sync stops, check your network connection, confirm that the workspace storage quota is not full, and restart the desktop app.',
            content_length: 180,
          },
        ],
      },
      {
        index: 2,
        subquery: 'Password correct-ah irukku',
        search_query: 'password credential login correct-ah irukku',
        retrieval_method: 'BM25 (support_agent.rag.advanced.BM25Index)',
        status: 'completed',
        duration_ms: 0.2,
        hit_count: 0,
        hits: [],
      },
    ],
    total_hits: 1,
  },
  aggregation: {
    total_hits_collected: 2,
    unique_hits_before_ranking: 1,
    duplicates_removed: 1,
    operations_performed: [
      'Collect hits in subquery order',
      'Deduplicate by chunk_id (fallback document_id|page|section), keeping the first occurrence',
      'rerank_hits(original_query) over 1 unique hit(s)',
      'compress_hits(query, max_chars=1200)',
      'Select Top-4 final hit(s)',
    ],
    reranking_function: 'support_agent.rag.advanced.rerank_hits',
    reranking_nature: 'Deterministic lexical overlap proxy, not a neural reranker.',
    compression_function: 'support_agent.rag.advanced.compress_hits',
    final_results: [
      {
        rank: 1,
        chunk_id: 'sample-product-handbook#chunk-3',
        document_id: 'sample-product-handbook',
        title: 'Nimbus Notes Product Handbook (synthetic sample)',
        filename: 'sample-product-handbook.md',
        section: 'Troubleshooting sync',
        page: null,
        score: 0.51,
        backend: 'reranked',
        snippet:
          'If sync stops, check your network connection, confirm that the workspace storage quota is not full, and restart the desktop app.',
        content_length: 180,
      },
    ],
    documents_selected_for_next_stage: [
      {
        document_id: 'sample-product-handbook',
        title: 'Nimbus Notes Product Handbook (synthetic sample)',
        filename: 'sample-product-handbook.md',
      },
    ],
    final_context_text:
      '[1] Nimbus Notes Product Handbook (synthetic sample)\nIf sync stops, check your network connection.',
    label:
      'Actual deterministic aggregation: dedupe -> rerank_hits -> compress_hits -> Top-K.',
  },
  final_output: {
    final_result_count: 1,
    note:
      'The final output is the consolidated retrieval context. This pipeline does not generate a final natural-language answer with an LLM.',
    answer_generated: false,
    llm_call_made: false,
    final_context_text:
      '[1] Nimbus Notes Product Handbook (synthetic sample)\nIf sync stops, check your network connection.',
  },
  architecture: {
    nodes: [
      {
        id: 'user',
        label: 'User',
        kind: 'entry',
        active: true,
        detail: 'Supplies the original natural-language query.',
      },
      {
        id: 'query_transformation',
        label: 'Query Transformation Pipeline',
        kind: 'process',
        active: true,
        detail: 'Coordinates the pipeline.',
      },
      {
        id: 'rewriting',
        label: 'Rewriting / Decomposition',
        kind: 'process',
        active: true,
        detail: 'Produces rewritten query and subqueries.',
      },
      {
        id: 'llm_agent',
        label: 'LLM or Agent',
        kind: 'agent',
        active: false,
        detail: 'No LLM call; AgenticRagRouter deterministic plan was used.',
      },
      {
        id: 'retrieval_tools',
        label: 'Retrieval Tools',
        kind: 'tool',
        active: true,
        detail: 'BM25Index.search() invoked once per subquery.',
      },
      {
        id: 'knowledge_base',
        label: 'Knowledge Base',
        kind: 'data',
        active: true,
        detail: '2 documents, 5 chunks.',
      },
      {
        id: 'aggregation',
        label: 'Result Aggregation',
        kind: 'process',
        active: true,
        detail: 'Collect, dedupe, rerank_hits, compress_hits, Top-K.',
      },
      {
        id: 'output',
        label: 'Output',
        kind: 'entry',
        active: true,
        detail: 'Final consolidated context.',
      },
    ],
    edges: [
      { source: 'user', target: 'query_transformation', label: 'raw query' },
      { source: 'llm_agent', target: 'retrieval_tools', label: 'route subqueries' },
    ],
    mermaid:
      'flowchart LR\n  U[User] --> QTP[Query Transformation Pipeline]',
  },
  execution: {
    mode: 'deterministic_code',
    llm_call_made: false,
    knowledge_source: 'builtin_sample',
  },
  label:
    'Actual execution of the deterministic query transformation, BM25 retrieval, and aggregation pipeline; no LLM call was made.',
}

const TRACE: PlaygroundTraceStep[] = [
  {
    name: 'query_rewriting',
    status: 'ok',
    duration_ms: 0.3,
    summary: 'rewrite_query() produced 6 terms.',
    evidence_kind: 'actual',
  },
  {
    name: 'retrieval_for_each_subquery',
    status: 'ok',
    duration_ms: 0.9,
    summary: 'BM25 retrieved 2 total hits.',
    evidence_kind: 'actual',
  },
]

describe('QueryTransformationPlayground', () => {
  it('renders query input, sample queries, auto-run, and no results before execution', () => {
    const html = renderToStaticMarkup(
      createElement(QueryTransformationPlayground),
    )
    const visible = visibleText(html)

    expect(visible).toContain('Query Transformation Playground')
    expect(visible).toContain('User query')
    expect(html).toContain('id="qt-query"')
    expect(visible).toContain(QUERY_TRANSFORMATION_SAMPLES[0].label)
    expect(visible).toContain(QUERY_TRANSFORMATION_SAMPLES[1].label)
    expect(visible).toContain('Auto-run stages')
    expect(visible).toContain('Run Query Transformation')
    expect(visible).toContain('Reset')
    expect(visible).not.toContain('Execution Pipeline')
    expect(visible).not.toContain('Initial Retrieval Results')
    expect(visible).not.toContain('After Reranking')
  })
})

describe('QueryTransformationResultView', () => {
  it('renders the stage pipeline, active stage details, and technical payloads', () => {
    const html = renderToStaticMarkup(
      createElement(QueryTransformationResultView, {
        result: RESULT,
        trace: TRACE,
        warnings: [],
        revealedCount: 8,
        activeStageId: 'query_rewriting',
        onSelectStage: () => undefined,
        onRevealNext: () => undefined,
        autoRun: true,
      }),
    )
    const visible = visibleText(html)

    expect(visible).toContain('8 of 8 stages revealed')
    expect(visible).toContain('Complete')
    for (const item of STAGES) {
      expect(visible).toContain(item.name)
    }
    expect(visible).toContain('Stage 3 of 8')
    expect(visible).toContain('Purpose of Query Rewriting.')
    expect(visible).toContain('Input received')
    expect(visible).toContain('Processing performed')
    expect(visible).toContain('Output generated')
    expect(visible).toContain('completed')
    expect(visible).toContain('Technical payload: input / processing / output')
    expect(html).toContain('aria-current="step"')
  })
  it('renders rewriting, decomposition, LLM boundary, retrieval, aggregation, architecture, trace, and final output', () => {
    const visible = visibleText(
      renderToStaticMarkup(
        createElement(QueryTransformationResultView, {
          result: RESULT,
          trace: TRACE,
          warnings: ['Sample warning for fallback visualization.'],
          revealedCount: 8,
          activeStageId: 'query_decomposition',
          onSelectStage: () => undefined,
          onRevealNext: () => undefined,
          autoRun: true,
        }),
      ),
    )
    expect(visible).toContain('Original Query')
    expect(visible).toContain('Rewritten Query')
    expect(visible).toContain('Why the query was rewritten')
    expect(visible).toContain('How intent was preserved')
    expect(visible).toContain('Terminology improvements')
    expect(visible).toContain('virtual')
    expect(visible).toContain('credential')
    expect(visible).toContain('Query Decomposition')
    expect(visible).toContain('Why generated')
    expect(visible).toContain('Information being retrieved')
    expect(visible).toContain(
      'Network connectivity troubleshooting and connection requirements.',
    )
    expect(visible).toContain('LLM / Agent Processing')
    expect(visible).toContain('No LLM call')
    expect(visible).toContain(
      'An LLM model is available in the runtime, but this pipeline uses deterministic code and does not invoke it.',
    )
    expect(visible).toContain(
      'No prompt was sent because no LLM call was made in this pipeline.',
    )
    expect(visible).toContain(
      'No model response exists because no LLM call was made.',
    )
    expect(visible).toContain('Structured input sent to AgenticRagRouter')
    expect(visible).toContain('AgenticRagRouter structured response')
    expect(visible).toContain('Retrieval for Each Subquery')
    expect(visible).toContain(
      'BM25 (support_agent.rag.advanced.BM25Index)',
    )
    expect(visible).toContain('score 0.51')
    expect(visible).toContain('sample-product-handbook.md')
    expect(visible).toContain(
      'If sync stops, check your network connection, confirm that the workspace storage quota is not full, and restart the desktop app.',
    )
    expect(visible).toContain('0 results retrieved for this subquery.')
    expect(visible).toContain('Result Aggregation')
    expect(visible).toContain('Duplicates removed')
    expect(visible).toContain('rerank_hits(original_query)')
    expect(visible).toContain('compress_hits(query, max_chars=1200)')
    expect(visible).toContain('Final consolidated results')
    expect(visible).toContain('[1] Nimbus Notes Product Handbook (synthetic sample)')
    expect(visible).toContain('Architecture')
    expect(visible).toContain('User')
    expect(visible).toContain('Query Transformation Pipeline')
    expect(visible).toContain('LLM or Agent')
    expect(visible).toContain('Not invoked')
    expect(visible).toContain('Execution Trace')
    expect(visible).toContain('retrieval_for_each_subquery')
    expect(visible).toContain('Sample warning for fallback visualization.')
    expect(visible).toContain('Final Output')
    expect(visible).toContain('Answer generated: no')
  })
  it('offers manual Next Stage progression when auto-run is off', () => {
    const visible = visibleText(
      renderToStaticMarkup(
        createElement(QueryTransformationResultView, {
          result: RESULT,
          trace: [],
          warnings: [],
          revealedCount: 2,
          activeStageId: 'query_analysis',
          onSelectStage: () => undefined,
          onRevealNext: () => undefined,
          autoRun: false,
        }),
      ),
    )
    expect(visible).toContain('2 of 8 stages revealed')
    expect(visible).toContain('Use Next Stage to continue the walkthrough.')
    expect(visible).toContain('Next Stage')
    expect(visible).toContain('In progress')
  })
})
