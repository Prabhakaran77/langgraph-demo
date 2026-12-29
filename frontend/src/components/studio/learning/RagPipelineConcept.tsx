import { useState } from 'react'

import { classNames } from '../../../lib/format'
import { formatNumber } from '../../../lib/studio'
import { StudioPill } from '../StudioUi'
import ConceptPlayer from './ConceptPlayer'
import type { ConceptModes, WatchStep } from './ConceptPlayer'

interface StageFact {
  label: string
  status: string
}

const RAG_NODES = [
  { id: 'query', label: 'Query' },
  { id: 'retrieve', label: 'Retrieve' },
  { id: 'rank', label: 'Rank' },
  { id: 'context', label: 'Context' },
  { id: 'generate', label: 'LLM' },
  { id: 'evaluate', label: 'Evaluate' },
  { id: 'answer', label: 'Answer' },
] as const

function RagFlow({ active }: { active: number }) {
  return (
    <div className="concept-flow rag-flow" aria-label="RAG pipeline">
      {RAG_NODES.map((node, index) => (
        <div
          className={classNames(
            'concept-flow__node',
            index === active && 'concept-flow__node--active',
            index < active && 'concept-flow__node--done',
          )}
          key={node.id}
        >
          <span>{index + 1}</span>
          <strong>{node.label}</strong>
        </div>
      ))}
    </div>
  )
}

const SAMPLE_CANDIDATES = [
  { title: 'Product setup guide', base: 0.71, rerank: 0.64 },
  { title: 'Reset instructions', base: 0.68, rerank: 0.91 },
  { title: 'Access policy', base: 0.66, rerank: 0.58 },
  { title: 'Ticket resolution notes', base: 0.61, rerank: 0.79 },
  { title: 'FAQ: reconnect', base: 0.57, rerank: 0.83 },
] as const

function ExploreRag() {
  const [topK, setTopK] = useState(3)
  const [rerank, setRerank] = useState(false)
  const ordered = [...SAMPLE_CANDIDATES].sort((left, right) =>
    rerank ? right.rerank - left.rerank : right.base - left.base,
  )
  const selected = ordered.slice(0, topK)
  return (
    <div className="learn-stack">
      <label className="studio__field studio__field--narrow">
        <span>How many chunks go into the context? ({topK})</span>
        <input
          type="range"
          min={1}
          max={5}
          value={topK}
          onChange={(event) => setTopK(Number(event.target.value))}
        />
      </label>
      <label className="studio__check">
        <input
          type="checkbox"
          checked={rerank}
          onChange={(event) => setRerank(event.target.checked)}
        />
        <span>Apply a reranker after retrieval</span>
      </label>
      <div className="rag-explore">
        <div className="rag-explore__list">
          {ordered.map((candidate, index) => {
            const score = rerank ? candidate.rerank : candidate.base
            const included = selected.includes(candidate)
            return (
              <div
                className={classNames(
                  'rag-explore__item',
                  included && 'rag-explore__item--selected',
                )}
                key={candidate.title}
              >
                <span>#{index + 1}</span>
                <strong>{candidate.title}</strong>
                <div className="rag-explore__track">
                  <span style={{ width: `${score * 100}%` }} />
                </div>
                <code>{score.toFixed(2)}</code>
                <em>{included ? 'in context' : 'dropped'}</em>
              </div>
            )
          })}
        </div>
        <div className="rag-explore__context">
          <strong>Context sent to the LLM</strong>
          {selected.map((candidate, index) => (
            <p key={candidate.title}>
              [S{index + 1}] {candidate.title}
            </p>
          ))}
          <span className="studio__muted">
            {topK} chunk(s) · order follows the {rerank ? 'rerank' : 'retrieval'}{' '}
            scores
          </span>
        </div>
      </div>
      <p className="studio__muted">
        Illustrative sample scores. They show the mechanism, not a real backend
        result.
      </p>
    </div>
  )
}

export default function RagPipelineConcept({
  documentTitle = '',
  stages = [],
  chunkCount = 0,
  vectorCount = 0,
  retrievalAvailable,
  initialMode,
}: {
  documentTitle?: string
  stages?: StageFact[]
  chunkCount?: number
  vectorCount?: number
  retrievalAvailable?: boolean
  initialMode?: 'watch' | 'explore' | 'experiment'
}) {
  const steps: WatchStep[] = [
    {
      title: 'A question arrives',
      detail:
        'The user query is the starting point. The agent may rewrite or expand it before searching.',
      visual: <RagFlow active={0} />,
    },
    {
      title: 'Retrieve candidates',
      detail:
        'The retriever compares the query with stored chunks using vectors, keywords, or both.',
      visual: <RagFlow active={1} />,
    },
    {
      title: 'Rank the candidates',
      detail:
        'Scores order the candidates. A reranker can reorder them using a second, more expensive signal.',
      visual: <RagFlow active={2} />,
    },
    {
      title: 'Assemble the context',
      detail:
        'Only the top chunks are placed into the prompt, with their source metadata and citation markers.',
      visual: <RagFlow active={3} />,
    },
    {
      title: 'The LLM generates',
      detail:
        'The model reads the question and context and produces a draft answer, possibly with tool calls.',
      visual: <RagFlow active={4} />,
    },
    {
      title: 'Evaluate the draft',
      detail:
        'The evaluator can accept the answer or reject it with feedback. A rejected draft can trigger a correction and another attempt.',
      visual: <RagFlow active={5} />,
    },
    {
      title: 'Return the answer',
      detail:
        'The accepted answer keeps its citations so the user can trace each claim back to a source chunk.',
      visual: <RagFlow active={6} />,
    },
  ]

  const modes: ConceptModes = {
    watch: {
      steps,
      note: 'This animation is conceptual. The real scores, chunks, prompts and evaluation are shown in the Trace/Debug panel and the stage labs.',
    },
    explore: {
      controls: null,
      visual: <ExploreRag />,
      note: 'Change top-k and reranking to see how context assembly changes.',
    },
    experiment: {
      content: (
        <div className="learn-stack">
          <div className="learn-chip-row">
            <StudioPill tone={documentTitle ? 'ok' : 'muted'}>
              {documentTitle || 'No document selected'}
            </StudioPill>
            <StudioPill tone={chunkCount > 0 ? 'ok' : 'muted'}>
              {formatNumber(chunkCount)} active chunk(s)
            </StudioPill>
            <StudioPill tone={vectorCount > 0 ? 'ok' : 'muted'}>
              {formatNumber(vectorCount)} stored vector(s)
            </StudioPill>
            <StudioPill tone={retrievalAvailable ? 'ok' : 'muted'}>
              Retrieval {retrievalAvailable ? 'has run' : 'not run'}
            </StudioPill>
          </div>
          <dl className="learn-facts">
            {stages.map((stage) => (
              <div key={stage.label}>
                <dt>{stage.label}</dt>
                <dd>{stage.status}</dd>
              </div>
            ))}
          </dl>
          <p className="studio__muted">
            These values come from the current Studio overview. Use the stage
            labs below to run real chunking, embeddings and retrieval.
          </p>
        </div>
      ),
      note: 'The experiment view reports the current real workflow state; it does not invent retrieval scores.',
    },
  }

  return (
    <ConceptPlayer
      title="RAG end to end"
      subtitle="Follow a question from retrieval to a verified answer."
      modes={modes}
      initialMode={initialMode}
      testId="concept-rag"
    />
  )
}
