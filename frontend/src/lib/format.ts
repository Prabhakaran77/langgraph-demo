export function classNames(
  ...parts: Array<string | false | null | undefined>
): string {
  return parts.filter(Boolean).join(' ')
}

export function formatTime(value?: string | null): string {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  return new Intl.DateTimeFormat(undefined, {
    hour: 'numeric',
    minute: '2-digit',
  }).format(date)
}

export function relativeTime(value?: string | null): string {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  const diffSeconds = Math.round((date.getTime() - Date.now()) / 1000)
  const formatter = new Intl.RelativeTimeFormat(undefined, { numeric: 'auto' })
  const abs = Math.abs(diffSeconds)
  if (abs < 60) return formatter.format(diffSeconds, 'second')
  if (abs < 3600) return formatter.format(Math.round(diffSeconds / 60), 'minute')
  if (abs < 86_400) {
    return formatter.format(Math.round(diffSeconds / 3600), 'hour')
  }
  if (abs < 604_800) {
    return formatter.format(Math.round(diffSeconds / 86_400), 'day')
  }
  return new Intl.DateTimeFormat(undefined, {
    month: 'short',
    day: 'numeric',
  }).format(date)
}

const TOOL_LABELS: Record<string, string> = {
  search_vpn_knowledge_base: 'Knowledge base search',
  create_support_ticket: 'Support ticket',
  check_vpn_user: 'VPN account lookup',
  provision_vpn_user: 'VPN provisioning',
  update_ticket: 'Ticket update',
}

export function humanizeTool(tool?: string): string {
  if (!tool) return 'Tool'
  if (TOOL_LABELS[tool]) return TOOL_LABELS[tool]
  return tool
    .replace(/[_-]+/g, ' ')
    .replace(/\b\w/g, (letter) => letter.toUpperCase())
}

const ARG_LABELS: Record<string, string> = {
  query: 'Query',
  employee_name: 'Employee',
  issue_type: 'Issue',
  description: 'Details',
  ticket_id: 'Ticket',
  status: 'Status',
}

export function summarizeArgs(args?: Record<string, unknown>): string {
  if (!args) return ''
  return Object.entries(args)
    .slice(0, 3)
    .map(([key, value]) => {
      const label = ARG_LABELS[key] ?? humanizeTool(key)
      const rendered =
        typeof value === 'string' ? value : JSON.stringify(value) || ''
      return `${label}: ${truncate(rendered.replace(/\s+/g, ' ').trim(), 90)}`
    })
    .filter((part) => !part.endsWith(': '))
    .join(' · ')
}

export function titleFromMessage(text: string): string {
  const clean = text.replace(/\s+/g, ' ').trim()
  if (!clean) return 'New conversation'
  return truncate(clean, 54)
}

export function truncate(text: string, max: number): string {
  if (text.length <= max) return text
  return `${text.slice(0, Math.max(0, max - 1)).trimEnd()}…`
}

export function formatScore(value: number): string {
  if (!Number.isFinite(value)) return ''
  if (value > 0 && value <= 1) return `${Math.round(value * 100)}% match`
  return `${Math.round(value)}%`
}

export function safeExternalUrl(value: string): string | null {
  try {
    const url = new URL(value)
    if (url.protocol === 'http:' || url.protocol === 'https:') {
      return url.toString()
    }
  } catch {
    // Not an absolute URL.
  }
  return null
}

/** Return a caught error's message, or a caller-provided fallback. */
export function errorText(caught: unknown, fallback: string): string {
  return caught instanceof Error ? caught.message : fallback
}
