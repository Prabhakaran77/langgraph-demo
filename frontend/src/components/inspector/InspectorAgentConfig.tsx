import { useCallback, useEffect, useState } from 'react'

import {
  getAgentConfig,
  getAgentConfigHistory,
  getAgentConfigPreview,
  rollbackAgentConfig,
  saveAgentConfig,
} from '../../api/client'
import type {
  AgentConfigPreviewResponse,
  AgentConfigResponse,
  AgentConfigVersion,
  AgentProfile,
} from '../../api/client'
import {
  applyPresetDraft,
  canSubmitConfig,
  changedProfileFields,
  cloneProfile,
  tokenEstimate,
} from '../../lib/agentConfig'
import { classNames } from '../../lib/format'
import { formatDateTime, formatNumber } from '../../lib/studio'
import { InlineError, StudioPill } from '../studio/StudioUi'
import { InspectorSection, UnavailableLine } from './InspectorShared'

const AVATARS = ['spark', 'shield', 'user', 'wrench', 'chat', 'book', 'ticket']

function errorText(caught: unknown, fallback: string): string {
  return caught instanceof Error ? caught.message : fallback
}

function Toggle({
  label,
  description,
  checked,
  disabled,
  onChange,
}: {
  label: string
  description: string
  checked: boolean
  disabled?: boolean
  onChange: (value: boolean) => void
}) {
  return (
    <label className="inspector__config-toggle" title={description}>
      <input
        type="checkbox"
        checked={checked}
        disabled={disabled}
        onChange={(event) => onChange(event.target.checked)}
      />
      <span>
        <strong>{label}</strong>
        <small>{description}</small>
      </span>
    </label>
  )
}

function PromptBlock({ label, text }: { label: string; text: string }) {
  return (
    <details className="studio__details">
      <summary>{label}</summary>
      <pre className="inspector__chunk-full">{text}</pre>
    </details>
  )
}

export default function InspectorAgentConfig() {
  const [config, setConfig] = useState<AgentConfigResponse | null>(null)
  const [history, setHistory] = useState<AgentConfigVersion[]>([])
  const [preview, setPreview] = useState<AgentConfigPreviewResponse | null>(null)
  const [previewError, setPreviewError] = useState('')
  const [draft, setDraft] = useState<AgentProfile | null>(null)
  const [presetId, setPresetId] = useState('')
  const [note, setNote] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    setError('')
    try {
      const [body, versions] = await Promise.all([
        getAgentConfig(),
        getAgentConfigHistory(),
      ])
      setConfig(body)
      setDraft(cloneProfile(body.active.profile))
      setHistory(versions.versions)
      try {
        setPreview(await getAgentConfigPreview())
        setPreviewError('')
      } catch (caught) {
        setPreview(null)
        setPreviewError(errorText(caught, 'Prompt preview unavailable.'))
      }
    } catch (caught) {
      setError(errorText(caught, 'Unable to load the agent configuration.'))
    }
  }, [])

  useEffect(() => {
    void Promise.resolve().then(load)
  }, [load])

  function update(patch: Partial<AgentProfile>): void {
    setDraft((current) => (current ? { ...current, ...patch } : current))
    setNotice('')
  }

  function toggleList(field: 'enabled_tools' | 'knowledge_sources', id: string): void {
    setDraft((current) => {
      if (!current) return current
      const values = current[field]
      return {
        ...current,
        [field]: values.includes(id)
          ? values.filter((item) => item !== id)
          : [...values, id],
      }
    })
    setNotice('')
  }

  const changed = config && draft ? changedProfileFields(config.active.profile, draft) : []
  const gate = canSubmitConfig({
    canEdit: config?.can_edit ?? false,
    busy,
    changed: changed.length > 0,
  })

  async function save(): Promise<void> {
    if (!draft || !gate.allowed) return
    setBusy(true)
    setError('')
    try {
      const result = await saveAgentConfig(draft, note)
      setNote('')
      setNotice(
        `Saved configuration version ${result.saved.version}. It applies to subsequent requests; an in-flight request keeps the version it started with.`,
      )
      await load()
    } catch (caught) {
      setError(errorText(caught, 'Unable to save the agent configuration.'))
    } finally {
      setBusy(false)
    }
  }

  async function restore(version: number): Promise<void> {
    if (!config?.can_edit) return
    if (!window.confirm(`Restore configuration version ${version}?`)) return
    setBusy(true)
    setError('')
    try {
      const result = await rollbackAgentConfig(
        version,
        `Restored from version ${version} via Agent Inspector.`,
      )
      setNotice(
        `Restored version ${version} as new active version ${result.saved.version}.`,
      )
      await load()
    } catch (caught) {
      setError(errorText(caught, 'Unable to restore that version.'))
    } finally {
      setBusy(false)
    }
  }

  function cancel(): void {
    if (!config) return
    setDraft(cloneProfile(config.active.profile))
    setNote('')
    setNotice('')
    setError('')
  }

  if (!config || !draft) {
    return (
      <div className="inspector__stack">
        <InspectorSection
          title="Agent Configuration"
          subtitle="Profile, instructions, tools, model, and version history."
        >
          {error ? <InlineError message={error} onRetry={() => void load()} /> : null}
          {!error ? <div className="studio__loading">Loading agent configuration…</div> : null}
        </InspectorSection>
      </div>
    )
  }

  const active = config.active
  const selectedPreset = config.presets.find((item) => item.id === presetId)

  return (
    <div className="inspector__stack">
      <InspectorSection
        title="Agent Configuration"
        subtitle={`Active profile ${active.profile.name} · version ${active.version} · applies to subsequent requests`}
        actions={
          <StudioPill tone={active.active ? 'ok' : 'warn'}>
            v{active.version}
          </StudioPill>
        }
      >
        {!config.can_edit ? (
          <p className="learn-note learn-note--info">
            You can view this configuration. An administrator role is required
            to change it.
          </p>
        ) : null}
        {error ? <InlineError message={error} onRetry={() => void load()} /> : null}
        {notice ? (
          <p className="learn-note learn-note--info" role="status">
            {notice}
          </p>
        ) : null}

        <div className="inspector__config-actions">
          <select
            value={presetId}
            onChange={(event) => setPresetId(event.target.value)}
            aria-label="Template"
          >
            <option value="">Choose a template…</option>
            {config.presets.map((item) => (
              <option key={item.id} value={item.id}>
                {item.profile.name || item.id}
              </option>
            ))}
          </select>
          <button
            type="button"
            className="studio__button studio__button--ghost studio__button--small"
            disabled={!selectedPreset}
            onClick={() => {
              if (!selectedPreset) return
              setDraft((current) =>
                current
                  ? applyPresetDraft(current, selectedPreset.profile)
                  : current,
              )
              setNotice(
                `Loaded the ${selectedPreset.profile.name} template into the draft. Review it and save to apply.`,
              )
            }}
          >
            Load template
          </button>
        </div>

        <div className="inspector__config-grid">
          <label>
            <span>Name</span>
            <input
              value={draft.name}
              maxLength={80}
              onChange={(event) => update({ name: event.target.value })}
            />
          </label>
          <label>
            <span>Avatar</span>
            <select
              value={draft.avatar}
              onChange={(event) => update({ avatar: event.target.value })}
            >
              {AVATARS.map((item) => (
                <option key={item} value={item}>
                  {item}
                </option>
              ))}
            </select>
          </label>
          <label>
            <span>Description</span>
            <input
              value={draft.description}
              maxLength={2000}
              onChange={(event) => update({ description: event.target.value })}
            />
          </label>
          <label>
            <span>Purpose</span>
            <input
              value={draft.purpose}
              maxLength={2000}
              onChange={(event) => update({ purpose: event.target.value })}
            />
          </label>
          <label>
            <span>Role</span>
            <input
              value={draft.role}
              maxLength={2000}
              onChange={(event) => update({ role: event.target.value })}
            />
          </label>
          <label>
            <span>Tone</span>
            <input
              value={draft.tone}
              maxLength={200}
              onChange={(event) => update({ tone: event.target.value })}
            />
          </label>
        </div>

        <div className="inspector__config-editor">
          <div className="inspector__config-editor-head">
            <strong>System instructions</strong>
            <span className="studio__muted">
              {formatNumber(draft.system_instructions.length)} chars · ~
              {formatNumber(tokenEstimate(draft.system_instructions))} tokens
            </span>
          </div>
          <textarea
            className="inspector__prompt-editor"
            rows={12}
            value={draft.system_instructions}
            placeholder="Describe how the agent should behave for this use case…"
            onChange={(event) =>
              update({ system_instructions: event.target.value })
            }
          />
          <div className="inspector__config-actions">
            <button
              type="button"
              className="studio__button studio__button--ghost studio__button--small"
              onClick={() => {
                void navigator.clipboard?.writeText(draft.system_instructions)
                setNotice('Instructions copied to the clipboard.')
              }}
            >
              Copy
            </button>
            <button
              type="button"
              className="studio__button studio__button--ghost studio__button--small"
              onClick={() =>
                update({
                  system_instructions: active.profile.system_instructions,
                })
              }
            >
              Reset
            </button>
            <button
              type="button"
              className="studio__button studio__button--small"
              disabled={!gate.allowed}
              title={gate.reason || undefined}
              onClick={() => void save()}
            >
              {busy ? 'Saving…' : 'Save'}
            </button>
            <button
              type="button"
              className="studio__button studio__button--ghost studio__button--small"
              disabled={busy}
              onClick={cancel}
            >
              Cancel
            </button>
          </div>
          <p className="studio__muted">
            Platform security instructions (authorization, tool guards, prompt
            injection defences) are enforced by the backend and cannot be
            overridden here.
          </p>
        </div>

        <div className="inspector__config-grid">
          <label>
            <span>Response length</span>
            <select
              value={draft.response_length}
              onChange={(event) => update({ response_length: event.target.value })}
            >
              {config.catalog.response_lengths.map((item) => (
                <option key={item} value={item}>{item}</option>
              ))}
            </select>
          </label>
          <label>
            <span>Response format</span>
            <select
              value={draft.response_format}
              onChange={(event) => update({ response_format: event.target.value })}
            >
              {config.catalog.response_formats.map((item) => (
                <option key={item} value={item}>{item}</option>
              ))}
            </select>
          </label>
          <label>
            <span>When knowledge is unavailable</span>
            <select
              value={draft.knowledge_fallback}
              onChange={(event) =>
                update({ knowledge_fallback: event.target.value })
              }
            >
              {config.catalog.knowledge_fallbacks.map((item) => (
                <option key={item} value={item}>{item}</option>
              ))}
            </select>
          </label>
          <label>
            <span>Domain restrictions</span>
            <input
              value={draft.domain_restrictions}
              maxLength={2000}
              onChange={(event) =>
                update({ domain_restrictions: event.target.value })
              }
            />
          </label>
        </div>

        <div className="inspector__config-toggles">
          <Toggle
            label="Use knowledge retrieval"
            description="Allow the agent to search the selected knowledge sources."
            checked={draft.use_knowledge}
            onChange={(value) => update({ use_knowledge: value })}
          />
          <Toggle
            label="Use tools"
            description="Allow enabled action tools such as ticket creation."
            checked={draft.use_tools}
            onChange={(value) => update({ use_tools: value })}
          />
          <Toggle
            label="Ask clarifying questions"
            description="Allow questions when required information is missing."
            checked={draft.ask_clarifying_questions}
            onChange={(value) => update({ ask_clarifying_questions: value })}
          />
          <Toggle
            label="Provide citations"
            description="Cite knowledge-base sources when retrieval is used."
            checked={draft.provide_citations}
            onChange={(value) => update({ provide_citations: value })}
          />
        </div>

        <div className="inspector__config-columns">
          <div>
            <strong>Knowledge sources</strong>
            {config.catalog.knowledge_sources.map((source) => (
              <label key={source.id} className="inspector__config-toggle" title={source.description}>
                <input
                  type="checkbox"
                  disabled={!draft.use_knowledge}
                  checked={draft.knowledge_sources.includes(source.id)}
                  onChange={() => toggleList('knowledge_sources', source.id)}
                />
                <span>
                  <strong>{source.label}</strong>
                  <small>{source.description}</small>
                </span>
              </label>
            ))}
            <p className="studio__muted">
              Manage the agent knowledge base itself in the Knowledge Base tab.
              RAG Studio documents are never used here.
            </p>
          </div>
          <div>
            <strong>Tools &amp; capabilities</strong>
            {config.catalog.tools.map((tool) => (
              <label key={tool.id} className="inspector__config-toggle" title={tool.description}>
                <input
                  type="checkbox"
                  disabled={
                    tool.kind === 'knowledge'
                      ? !draft.use_knowledge
                      : !draft.use_tools
                  }
                  checked={draft.enabled_tools.includes(tool.id)}
                  onChange={() => toggleList('enabled_tools', tool.id)}
                />
                <span>
                  <strong>{tool.label}</strong>
                  <small>{tool.description}</small>
                </span>
              </label>
            ))}
            <p className="studio__muted">
              Disabled tools are removed from the agent for subsequent requests.
              Their own authorization and validation rules still apply when
              enabled.
            </p>
          </div>
        </div>

        <div className="inspector__config-grid">
          <label>
            <span>Provider</span>
            <select
              value={draft.provider}
              onChange={(event) => update({ provider: event.target.value })}
            >
              {config.catalog.supported_providers.map((item) => (
                <option key={item} value={item}>{item}</option>
              ))}
            </select>
          </label>
          <label>
            <span>Model</span>
            <input
              value={draft.model}
              maxLength={160}
              onChange={(event) => update({ model: event.target.value })}
            />
          </label>
          <label>
            <span>Temperature (optional)</span>
            <input
              type="number"
              min={0}
              max={2}
              step={0.1}
              value={draft.temperature ?? ''}
              onChange={(event) =>
                update({
                  temperature:
                    event.target.value === ''
                      ? null
                      : Number(event.target.value),
                })
              }
            />
          </label>
          <label>
            <span>Max output tokens (optional)</span>
            <input
              type="number"
              min={64}
              max={8192}
              value={draft.max_output_tokens ?? ''}
              onChange={(event) =>
                update({
                  max_output_tokens:
                    event.target.value === ''
                      ? null
                      : Number(event.target.value),
                })
              }
            />
          </label>
        </div>
        <p className="studio__muted">
          {config.catalog.model_configured
            ? 'The provider credential is configured on the server and is never shown here.'
            : 'No provider credential is configured on the server; requests will fail until an administrator sets it.'}
        </p>

        <div className="inspector__config-save">
          <input
            placeholder="Version note (optional)"
            value={note}
            maxLength={400}
            onChange={(event) => setNote(event.target.value)}
          />
          <button
            type="button"
            className="studio__button studio__button--small"
            disabled={!gate.allowed}
            title={gate.reason || undefined}
            onClick={() => void save()}
          >
            {busy ? 'Saving…' : 'Save configuration'}
          </button>
          <button
            type="button"
            className="studio__button studio__button--ghost studio__button--small"
            disabled={busy}
            onClick={cancel}
          >
            Cancel
          </button>
          {changed.length ? (
            <span className="studio__muted">
              Changed: {changed.join(', ')}
            </span>
          ) : null}
        </div>
      </InspectorSection>

      <InspectorSection
        title="Assembled prompt"
        subtitle="Configured instructions versus the templates sent to the model. Runtime context is inserted at execution time."
      >
        {previewError ? <UnavailableLine>{previewError}</UnavailableLine> : null}
        {preview ? (
          <>
            <div className="inspector__stats">
              <div><span>Prompt version</span><strong>{preview.prompt_version}</strong></div>
              <div><span>Profile</span><strong>{preview.profile_id}</strong></div>
              <div><span>Agent</span><strong>{preview.agent_name}</strong></div>
            </div>
            <p className="studio__muted">{preview.note}</p>
            <PromptBlock label="Configured instructions" text={preview.configured_instructions || '(none)'} />
            <PromptBlock label="Business rules assembled for the executor" text={preview.business_rules} />
            <PromptBlock label="Planner system prompt" text={preview.planner} />
            <PromptBlock label="Executor template" text={preview.executor_template} />
            <PromptBlock label="Judge system prompt" text={preview.judge} />
          </>
        ) : null}
      </InspectorSection>

      <InspectorSection
        title="Version history"
        subtitle="Every save is an immutable snapshot. Restoring creates a new active version."
      >
        {history.length ? (
          <div className="inspector__version-list">
            {history.map((item) => (
              <div
                key={item.version}
                className={classNames(
                  'inspector__version-row',
                  item.active && 'is-active',
                )}
              >
                <div>
                  <strong>v{item.version}</strong>{' '}
                  <span>{item.name}</span>{' '}
                  {item.active ? <StudioPill tone="ok">active</StudioPill> : null}
                  <div className="studio__muted">
                    {formatDateTime(item.created_at)} · {item.created_by}
                  </div>
                  {item.note ? <p>{item.note}</p> : null}
                </div>
                <button
                  type="button"
                  className="studio__button studio__button--ghost studio__button--small"
                  disabled={item.active || busy || !config.can_edit}
                  onClick={() => void restore(item.version)}
                >
                  Restore
                </button>
              </div>
            ))}
          </div>
        ) : (
          <p className="studio__muted">No versions recorded.</p>
        )}
      </InspectorSection>
    </div>
  )
}
