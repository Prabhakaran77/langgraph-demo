/**
 * Per-page-load browser session identity for NEXUS Studio document storage.
 *
 * The id is intentionally kept in module memory (not localStorage or
 * sessionStorage), so a page refresh or a new tab starts a fresh session and
 * old uploaded documents are never restored.
 */
function createSessionId(): string {
  const cryptoObject = globalThis.crypto
  if (cryptoObject && typeof cryptoObject.randomUUID === 'function') {
    return cryptoObject.randomUUID()
  }
  return `studio-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`
}

const STUDIO_SESSION_ID = createSessionId()

export function getStudioSessionId(): string {
  return STUDIO_SESSION_ID
}

export function studioSessionHeaders(
  moduleId?: string,
): Record<string, string> {
  const headers: Record<string, string> = {
    'X-Studio-Session-Id': STUDIO_SESSION_ID,
  }
  if (moduleId && moduleId.trim()) {
    headers['X-Studio-Module-Id'] = moduleId.trim()
  }
  return headers
}
