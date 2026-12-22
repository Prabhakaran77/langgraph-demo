/**
 * Shared HTTP error extraction for the typed API clients.
 *
 * FastAPI returns either a string detail or a list of validation objects.
 * Clients differ only in their status-specific fallback messages.
 */
export async function readError(
  response: Response,
  overrides: Record<number, string> = {},
): Promise<string> {
  try {
    const payload = (await response.json()) as { detail?: unknown }
    if (typeof payload.detail === 'string') return payload.detail
    if (Array.isArray(payload.detail)) {
      return payload.detail
        .map((item) =>
          typeof item === 'object' && item && 'msg' in item
            ? String((item as { msg?: unknown }).msg ?? '')
            : String(item),
        )
        .filter(Boolean)
        .join('; ')
    }
  } catch {
    // Fall through to the status-based message.
  }
  const override = overrides[response.status]
  if (override) return override
  return response.statusText || `Request failed with status ${response.status}`
}
