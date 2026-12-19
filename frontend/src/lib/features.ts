/**
 * Frontend feature flags.
 *
 * Visual learning and offline hashing are implemented but disabled by
 * default. Enable them without code changes with VITE_VISUAL_LEARNING=1 or
 * VITE_OFFLINE_HASHING=1 at dev/build time.
 */
export function flagEnabled(value: unknown, fallback = false): boolean {
  if (value === undefined || value === null || value === '') return fallback
  return ['1', 'true', 'yes', 'on'].includes(
    String(value).trim().toLowerCase(),
  )
}

export const VISUAL_LEARNING_ENABLED = flagEnabled(
  import.meta.env.VITE_VISUAL_LEARNING,
  false,
)

export const OFFLINE_HASHING_ENABLED = flagEnabled(
  import.meta.env.VITE_OFFLINE_HASHING,
  false,
)
