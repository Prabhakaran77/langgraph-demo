import { useState } from 'react'

import { saveStudioExperiment } from '../../api/studio'
import { InlineError } from './StudioUi'

export default function SaveExperimentForm({
  kind,
  documentId,
  documentTitle,
  config,
  metrics,
  defaultName,
}: {
  kind: string
  documentId: string
  documentTitle: string
  config: Record<string, unknown>
  metrics: Record<string, unknown>
  defaultName: string
}) {
  const [name, setName] = useState(defaultName)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [savedId, setSavedId] = useState('')

  async function handleSave(): Promise<void> {
    setBusy(true)
    setError('')
    setSavedId('')
    try {
      const saved = await saveStudioExperiment({
        name: name.trim() || defaultName,
        kind,
        document_id: documentId,
        document_title: documentTitle,
        config,
        metrics,
      })
      setSavedId(saved.id)
    } catch (caught) {
      setError(
        caught instanceof Error ? caught.message : 'Unable to save experiment.',
      )
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="studio__save">
      <div className="studio__save-row">
        <input
          type="text"
          value={name}
          maxLength={120}
          placeholder="Experiment name"
          aria-label="Experiment name"
          onChange={(event) => setName(event.target.value)}
        />
        <button
          type="button"
          className="studio__button studio__button--ghost studio__button--small"
          disabled={busy}
          onClick={() => void handleSave()}
        >
          {busy ? 'Saving…' : 'Save experiment'}
        </button>
      </div>
      {savedId ? (
        <p className="studio__muted">
          Saved as <code>{savedId}</code>. Open the Experiments stage to compare
          it with another run.
        </p>
      ) : null}
      {error ? <InlineError message={error} /> : null}
    </div>
  )
}
