import type {
  StudioChunkDetailResponse,
  StudioCleaningOption,
  StudioCleaningPreview,
} from '../api/studio'

export type ChunkViewMode = 'raw' | 'formatted' | 'markdown' | 'json'

export const CHUNK_VIEW_MODES: ChunkViewMode[] = [
  'raw',
  'formatted',
  'markdown',
  'json',
]

export interface ResolvedChunkView {
  mode: ChunkViewMode
  available: boolean
  text: string
  inferred: string[]
  note: string
}

/**
 * Resolve one presentation mode. Raw is always the exact stored text; derived
 * modes may be unavailable but never replace or mutate raw.
 */
export function resolveChunkView(
  detail: Pick<StudioChunkDetailResponse, 'views'> | null,
  mode: ChunkViewMode,
): ResolvedChunkView {
  const raw = detail?.views?.raw ?? ''
  if (!detail) {
    return {
      mode,
      available: false,
      text: '',
      inferred: [],
      note: 'Chunk detail has not loaded yet.',
    }
  }
  if (mode === 'raw') {
    return {
      mode,
      available: true,
      text: raw,
      inferred: [],
      note: 'Exact stored chunk text, unchanged.',
    }
  }
  if (mode === 'json') {
    return {
      mode,
      available: true,
      text: JSON.stringify(detail.views.json, null, 2),
      inferred: [],
      note: 'Structured representation of the chunk and its metadata.',
    }
  }
  const view = mode === 'formatted' ? detail.views.formatted : detail.views.markdown
  return {
    mode,
    available: Boolean(view?.available),
    text: view?.text ?? '',
    inferred: view?.inferred ?? [],
    note: view?.note ?? '',
  }
}

/** Single-expansion architecture: opening a card closes the previous one. */
export function toggleExpandedChunk(
  current: string | null,
  chunkId: string,
): string | null {
  return current === chunkId ? null : chunkId
}

export function defaultCleaningSelection(
  options: StudioCleaningOption[],
): string[] {
  return options.filter((option) => option.default).map((option) => option.id)
}

/** Accepting a preview is not enough: an explicit confirmation is required. */
export function canApplyCleaning(
  preview: StudioCleaningPreview | null,
  accepted: boolean,
  confirmed: boolean,
): { allowed: boolean; reason: string } {
  if (!preview) return { allowed: false, reason: 'Generate a cleaning preview first.' }
  if (!preview.stats.changed) {
    return { allowed: false, reason: 'The proposal does not change the content.' }
  }
  if (!accepted) {
    return { allowed: false, reason: 'Accept the preview before applying it.' }
  }
  if (!confirmed) {
    return {
      allowed: false,
      reason: 'Confirm that a new version will be created and re-indexed.',
    }
  }
  return { allowed: true, reason: '' }
}

export function cleaningChangeSummary(preview: StudioCleaningPreview): string {
  if (!preview.changes.length) return 'No changes proposed.'
  return preview.changes
    .map((change) => `${change.label} (${change.count})`)
    .join(' · ')
}

/** Plain-text download without touching stored content. */
export function downloadText(filename: string, text: string): boolean {
  if (
    typeof document === 'undefined' ||
    typeof URL === 'undefined' ||
    typeof Blob === 'undefined'
  ) {
    return false
  }
  const blob = new Blob([text], { type: 'text/plain;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  anchor.rel = 'noreferrer'
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  URL.revokeObjectURL(url)
  return true
}
