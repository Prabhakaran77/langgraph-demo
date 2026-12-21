import { describe, expect, it } from 'vitest'

import type { AgentProfile } from '../api/client'
import {
  applyPresetDraft,
  canSubmitConfig,
  changedProfileFields,
  cloneProfile,
  tokenEstimate,
} from './agentConfig'

const profile = {
  profile_id: 'vpn_support',
  name: 'VPN Support Assistant',
  description: '',
  purpose: '',
  avatar: 'shield',
  system_instructions: 'Help with VPN issues.',
  role: 'VPN support',
  tone: 'professional',
  response_length: 'concise',
  response_format: 'markdown',
  domain_restrictions: '',
  knowledge_fallback: 'escalate',
  use_knowledge: true,
  use_tools: true,
  ask_clarifying_questions: true,
  provide_citations: true,
  enabled_tools: ['search_vpn_knowledge_base'],
  knowledge_sources: ['corpus'],
  provider: 'google',
  model: 'gemini-test',
  temperature: null,
  max_output_tokens: null,
} as AgentProfile

describe('agent config helpers', () => {
  it('estimates tokens from characters', () => {
    expect(tokenEstimate('')).toBe(0)
    expect(tokenEstimate('12345')).toBe(2)
  })

  it('clones without sharing arrays', () => {
    const copy = cloneProfile(profile)
    copy.enabled_tools.push('create_support_ticket')
    expect(profile.enabled_tools).toEqual(['search_vpn_knowledge_base'])
  })

  it('reports only changed fields', () => {
    const draft = { ...cloneProfile(profile), name: 'HR Assistant' }
    expect(changedProfileFields(profile, draft)).toEqual(['name'])
    expect(changedProfileFields(profile, cloneProfile(profile))).toEqual([])
  })

  it('applies a preset to a draft without dropping unrelated settings', () => {
    const draft = applyPresetDraft(profile, {
      profile_id: 'hr_assistant',
      name: 'HR Assistant',
      use_tools: false,
    })
    expect(draft.name).toBe('HR Assistant')
    expect(draft.model).toBe('gemini-test')
  })

  it('requires edit permission, an idle editor, and an actual change', () => {
    expect(canSubmitConfig({ canEdit: false, busy: false, changed: true }).allowed).toBe(false)
    expect(canSubmitConfig({ canEdit: true, busy: true, changed: true }).allowed).toBe(false)
    expect(canSubmitConfig({ canEdit: true, busy: false, changed: false }).allowed).toBe(false)
    expect(canSubmitConfig({ canEdit: true, busy: false, changed: true }).allowed).toBe(true)
  })
})
