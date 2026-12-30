import type {
  PlaygroundEvidenceKind,
  PlaygroundStepId,
} from '../api/playground'
import { formatBytes, formatMs } from './studio'

export const PLAYGROUND_STEPS: readonly {
  id: PlaygroundStepId
  label: string
}[] = [
  { id: 'learn', label: 'Learn' },
  { id: 'configure', label: 'Configure' },
  { id: 'execute', label: 'Execute' },
  { id: 'visualize', label: 'Visualize' },
  { id: 'compare', label: 'Compare' },
  { id: 'evaluate', label: 'Evaluate' },
  { id: 'debug', label: 'Debug' },
  { id: 'save', label: 'Save' },
]

export function isEvidenceKind(value: unknown): value is PlaygroundEvidenceKind {
  return value === 'actual' || value === 'estimated' || value === 'simulated'
}

export function formatMetricValue(value: unknown, unit = ''): string {
  if (value === null || value === undefined || value === '') return '—'
  if (typeof value === 'boolean') return value ? 'Yes' : 'No'
  if (typeof value === 'string') {
    return unit ? `${value} ${unit}` : value
  }
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—'
  if (unit === 'ms') return formatMs(value)
  if (unit === 'bytes') return formatBytes(value)
  if (unit === 'tokens') {
    return `${Math.round(value).toLocaleString()} tokens`
  }
  const digits = Number.isInteger(value) ? 0 : 4
  const text = value.toLocaleString(undefined, {
    maximumFractionDigits: digits,
    minimumFractionDigits: 0,
  })
  return unit ? `${text} ${unit}` : text
}

export function formatDelta(value: unknown, unit = ''): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—'
  const magnitude = formatMetricValue(Math.abs(value), unit)
  if (value > 0) return `+${magnitude}`
  if (value < 0) return `-${magnitude}`
  return magnitude
}

export function asRecord(value: unknown): Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {}
}

export function asArray(value: unknown): unknown[] {
  return Array.isArray(value) ? value : []
}

export function asText(value: unknown, fallback = ''): string {
  if (typeof value === 'string') return value
  if (typeof value === 'number' || typeof value === 'boolean') {
    return String(value)
  }
  return fallback
}

export function asNumber(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null
}

export function asNumberRecord(value: unknown): Record<string, number> {
  const result: Record<string, number> = {}
  for (const [key, item] of Object.entries(asRecord(value))) {
    if (typeof item === 'number' && Number.isFinite(item)) result[key] = item
  }
  return result
}

export function asBoolRecord(value: unknown): Record<string, boolean> {
  const result: Record<string, boolean> = {}
  for (const [key, item] of Object.entries(asRecord(value))) {
    if (typeof item === 'boolean') result[key] = item
  }
  return result
}
