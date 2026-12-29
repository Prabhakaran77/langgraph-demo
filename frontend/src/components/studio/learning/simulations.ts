/** Deterministic browser-side simulations used by the learning concepts. */

export interface SplitChunk {
  index: number
  start: number
  end: number
  text: string
}

export function simulateFixedChunks(
  text: string,
  size: number,
  overlap: number,
): SplitChunk[] {
  const safeSize = Math.max(1, Math.trunc(size))
  const safeOverlap = Math.max(0, Math.min(Math.trunc(overlap), safeSize - 1))
  const step = Math.max(1, safeSize - safeOverlap)
  const chunks: SplitChunk[] = []
  for (let start = 0; start < text.length; start += step) {
    const end = Math.min(text.length, start + safeSize)
    chunks.push({
      index: chunks.length,
      start,
      end,
      text: text.slice(start, end),
    })
    if (end >= text.length) break
  }
  return chunks
}

export function hashWords(text: string): string[] {
  return (text.toLowerCase().match(/[a-z0-9]+/g) ?? []).slice(0, 12)
}

export function hashFeatures(text: string): string[] {
  const tokens = hashWords(text)
  return [
    ...tokens,
    ...tokens
      .slice(0, -1)
      .map((token, index) => `${token}_${tokens[index + 1]}`),
  ]
}

function fnv1a(value: string): number {
  let hash = 2166136261
  for (let index = 0; index < value.length; index += 1) {
    hash ^= value.charCodeAt(index)
    hash = Math.imul(hash, 16777619)
  }
  return hash >>> 0
}

/**
 * Small browser-side illustration of feature hashing. It uses the same idea
 * as the backend probe (hash features into signed positions, then normalize)
 * but a different hash, so it is never presented as backend output.
 */
export function simulateHashVector(text: string, dimensions: number): number[] {
  const size = Math.max(1, Math.trunc(dimensions))
  const values = new Array<number>(size).fill(0)
  for (const feature of hashFeatures(text)) {
    const hash = fnv1a(feature)
    const position = hash % size
    const sign = hash & 1 ? -1 : 1
    values[position] += sign
  }
  const norm = Math.sqrt(values.reduce((total, value) => total + value * value, 0))
  return norm === 0 ? values : values.map((value) => value / norm)
}

export interface SamplePoint {
  id: string
  x: number
  y: number
  label: string
}

export const SAMPLE_POINTS: SamplePoint[] = [
  { id: 'A', x: 18, y: 72, label: 'Product setup' },
  { id: 'B', x: 28, y: 42, label: 'Reset profile' },
  { id: 'C', x: 43, y: 61, label: 'Access policy' },
  { id: 'D', x: 62, y: 34, label: 'MFA prompt' },
  { id: 'E', x: 72, y: 66, label: 'DNS failure' },
  { id: 'F', x: 52, y: 20, label: 'Install client' },
  { id: 'G', x: 35, y: 82, label: 'Ticket notes' },
  { id: 'H', x: 82, y: 46, label: 'Gateway' },
]

export const SAMPLE_QUERY = { x: 56, y: 48 }

export function rankNearest(
  k: number,
): Array<SamplePoint & { distance: number }> {
  return SAMPLE_POINTS.map((point) => ({
    ...point,
    distance: Math.hypot(point.x - SAMPLE_QUERY.x, point.y - SAMPLE_QUERY.y),
  }))
    .sort((left, right) => left.distance - right.distance)
    .slice(0, Math.max(1, Math.min(SAMPLE_POINTS.length, Math.trunc(k))))
}
