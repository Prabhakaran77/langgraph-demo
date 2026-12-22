/**
 * Session-scoped navigation state for multi-stage workflows.
 *
 * This only stores UI navigation (active stage, selected document, query
 * inputs). Generated results always come from the backend, never from here.
 */

export interface StageStorage {
  getItem(key: string): string | null
  setItem(key: string, value: string): void
  removeItem(key: string): void
}

const PREFIX = 'nexus:workflow:'

function defaultStorage(): StageStorage | null {
  try {
    return typeof sessionStorage === 'undefined' ? null : sessionStorage
  } catch {
    return null
  }
}

export function readStageState<T>(
  key: string,
  storage: StageStorage | null = defaultStorage(),
): T | null {
  if (!storage) return null
  try {
    const raw = storage.getItem(PREFIX + key)
    return raw ? (JSON.parse(raw) as T) : null
  } catch {
    return null
  }
}

export function writeStageState<T>(
  key: string,
  value: T | null,
  storage: StageStorage | null = defaultStorage(),
): void {
  if (!storage) return
  try {
    if (value === null) storage.removeItem(PREFIX + key)
    else storage.setItem(PREFIX + key, JSON.stringify(value))
  } catch {
    // Storage can be unavailable (private mode, quota). Navigation state is
    // best-effort; results still come from the backend.
  }
}
