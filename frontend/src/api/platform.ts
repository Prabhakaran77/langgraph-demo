import { readError as readSharedError } from './errors'

import type {
  ApprovalItem,
  AuditItem,
  PlatformCatalog,
  PlatformEvaluation,
} from './types'

const JSON_HEADERS = { 'Content-Type': 'application/json' }

const PLATFORM_ERROR_OVERRIDES: Record<number, string> = {
  401: 'Sign in to view the platform console.',
  403: 'Administrator access is required.',
  503: 'Platform services are not configured.',
}

function readError(response: Response): Promise<string> {
  return readSharedError(response, PLATFORM_ERROR_OVERRIDES)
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
