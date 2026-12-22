import type { AgentProfile } from '../api/client'

/** Rough token estimate used only for the editor counter. */
export function tokenEstimate(text: string): number {
  return Math.max(0, Math.ceil((text || '').length / 4))
}

export function cloneProfile(profile: AgentProfile): AgentProfile {
  return JSON.parse(JSON.stringify(profile)) as AgentProfile
}

/** Fields whose draft value differs from the active saved configuration. */
export function changedProfileFields(
  active: AgentProfile,
  draft: AgentProfile,
): string[] {
  const fields = Object.keys(draft) as Array<keyof AgentProfile>
  return fields
    .filter(
      (field) => JSON.stringify(active[field]) !== JSON.stringify(draft[field]),
    )
    .sort()
}

export function applyPresetDraft(
  draft: AgentProfile,
  preset: Partial<AgentProfile>,
): AgentProfile {
  return { ...draft, ...preset }
}

export function canSubmitConfig(input: {
  canEdit: boolean
  busy: boolean
  changed: boolean
}): { allowed: boolean; reason: string } {
  if (!input.canEdit) {
    return { allowed: false, reason: 'Administrator role required to save.' }
  }
  if (input.busy) return { allowed: false, reason: 'Saving…' }
  if (!input.changed) return { allowed: false, reason: 'No changes to save.' }
  return { allowed: true, reason: '' }
}
