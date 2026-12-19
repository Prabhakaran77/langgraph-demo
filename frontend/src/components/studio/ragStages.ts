export type RagStageId =
  | 'upload'
  | 'chunking'
  | 'embedding'
  | 'vector'
  | 'retrieval'
  | 'experiments'

export type RagStageStatus = 'current' | 'completed' | 'available' | 'waiting'

export interface RagStageDefinition {
  id: RagStageId
  label: string
  description: string
  hint: string
}

export interface RagStage extends RagStageDefinition {
  index: number
  status: RagStageStatus
  blocked: boolean
  complete: boolean
  prerequisite: string
}

export interface RagStageInputs {
  activeStage: RagStageId
  hasDocument: boolean
  hasChunks: boolean
  hasVectors: boolean
  hasRetrieval: boolean
  experimentCount: number
  chunkingDirty: boolean
  embeddingDirty: boolean
}

export const RAG_STAGES: RagStageDefinition[] = [
  {
    id: 'upload',
    label: 'Upload',
    description: 'Add and extract a document',
    hint: 'Upload a document for this session. It is parsed and its text is extracted; nothing is chunked yet.',
  },
  {
    id: 'chunking',
    label: 'Chunking',
    description: 'Split text and compare strategies',
    hint: 'Chunking turns one document into smaller pieces that retrieval can return. Run it to save active chunks.',
  },
  {
    id: 'embedding',
    label: 'Embeddings',
    description: 'Turn chunks into vectors',
    hint: 'Embeddings map each active chunk to a list of numbers and store them for this session.',
  },
  {
    id: 'vector',
    label: 'Vector storage',
    description: 'Follow a record into the store',
    hint: 'A stored vector record combines chunk text, its embedding, and metadata for this session.',
  },
  {
    id: 'retrieval',
    label: 'Retrieval',
    description: 'Search and inspect matches',
    hint: 'Retrieval scores candidates and returns the best chunks you are allowed to see.',
  },
  {
    id: 'experiments',
    label: 'Compare',
    description: 'Save runs and compare them',
    hint: 'Saved runs for this document keep their settings so you can compare what changed.',
  },
]

/**
 * Resolve the six-stage navigation state from the current workflow inputs.
 * Pure so the gating and invalidation rules can be tested without rendering.
 */
export function resolveRagStages(input: RagStageInputs): RagStage[] {
  const chunksFresh = input.hasChunks && !input.chunkingDirty
  const vectorsFresh =
    input.hasVectors && !input.chunkingDirty && !input.embeddingDirty
  return RAG_STAGES.map((definition, index) => {
    let ready = true
    let complete = false
    let prerequisite = ''
    switch (definition.id) {
      case 'upload':
        complete = input.hasDocument
        break
      case 'chunking':
        ready = input.hasDocument
        complete = chunksFresh
        prerequisite = 'Upload a document in Stage 1 first.'
        break
      case 'embedding':
        ready = chunksFresh
        complete = vectorsFresh
        prerequisite = !input.hasDocument
          ? 'Upload a document in Stage 1 first.'
          : input.chunkingDirty
            ? 'Re-run Stage 2 chunking after changing its settings.'
            : 'Run Stage 2 chunking for this document first.'
        break
      case 'vector':
        ready = vectorsFresh
        complete = vectorsFresh
        prerequisite = !input.hasDocument
          ? 'Upload a document in Stage 1 first.'
          : input.chunkingDirty
            ? 'Re-run Stage 2 chunking after changing its settings.'
            : input.embeddingDirty
              ? 'Re-run Stage 3 embeddings after changing the vector size.'
              : 'Generate embeddings in Stage 3 first.'
        break
      case 'retrieval':
        ready = chunksFresh
        complete = chunksFresh && input.hasRetrieval
        prerequisite = !input.hasDocument
          ? 'Upload a document in Stage 1 first.'
          : input.chunkingDirty
            ? 'Re-run Stage 2 chunking after changing its settings.'
            : 'Run Stage 2 chunking for this document first.'
        break
      case 'experiments':
        ready = input.hasDocument
        complete = input.hasDocument && input.experimentCount > 0
        prerequisite = 'Upload a document in Stage 1 first.'
        break
      default:
        break
    }
    const status: RagStageStatus =
      definition.id === input.activeStage
        ? 'current'
        : !ready
          ? 'waiting'
          : complete
            ? 'completed'
            : 'available'
    return {
      ...definition,
      index,
      status,
      blocked: !ready,
      complete,
      prerequisite,
    }
  })
}

export function fallbackRagStage(
  stages: RagStage[],
  requested: RagStageId,
): RagStageId {
  const requestedIndex = stages.findIndex((stage) => stage.id === requested)
  for (let index = requestedIndex - 1; index >= 0; index -= 1) {
    if (!stages[index].blocked) return stages[index].id
  }
  const firstOpen = stages.find((stage) => !stage.blocked)
  return firstOpen?.id ?? 'upload'
}
