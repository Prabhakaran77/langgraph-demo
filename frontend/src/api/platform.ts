import type {
  ApprovalItem,
  AuditItem,
  PlatformCatalog,
  PlatformEvaluation,
} from './types'

const JSON_HEADERS = { 'Content-Type': 'application/json' }

async function readError(response: Response): Promise<string> {
  try {
    const payload = (await response.json()) as { detail?: unknown }
    if (typeof payload.detail === 'string') return payload.detail
  } catch {
    // Fall through to a generic message.
  }
  if (response.status === 401) return 'Sign in to view the platform console.'
  if (response.status === 403) return 'Administrator access is required.'
  if (response.status === 503) return 'Platform services are not configured.'
  return response.statusText || `Request failed with status ${response.status}`
}

async function readJson<T>(response: Response): Promise<T> {
  if (!response.ok) throw new Error(await readError(response))
  return (await response.json()) as T
}

export async function getPlatformCatalog(): Promise<PlatformCatalog> {
  return readJson<PlatformCatalog>(await fetch('/api/platform/catalog'))
}

export async function getPlatformEvaluation(): Promise<PlatformEvaluation> {
  return readJson<PlatformEvaluation>(await fetch('/api/platform/evaluation'))
}

export async function listApprovals(): Promise<{
  items: ApprovalItem[]
  summary: { total: number; pending: number; approved: number; rejected: number }
}> {
  return readJson(await fetch('/api/platform/approvals?status=pending'))
}

export async function decideApproval(
  id: string,
  decision: 'approve' | 'reject',
  reason = '',
): Promise<ApprovalItem> {
  return readJson<ApprovalItem>(
    await fetch(`/api/platform/approvals/${encodeURIComponent(id)}`, {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify({ decision, reason }),
    }),
  )
}

export async function listAudit(limit = 12): Promise<{
  items: AuditItem[]
  summary: { total: number; outcomes: Record<string, number> }
}> {
  return readJson(await fetch(`/api/platform/audit?limit=${limit}`))
}
