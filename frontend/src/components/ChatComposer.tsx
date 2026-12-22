import { useEffect, useRef, useState } from 'react'

import { uploadKnowledgeDocument } from '../api/client'
import { classNames } from '../lib/format'
import Icon from './Icon'

const MAX_LENGTH = 8000

const KNOWLEDGE_FILE_TYPES = '.md,.markdown,.html,.htm,.txt,.pdf'

interface ChatComposerProps {
  disabled: boolean
  streaming: boolean
  currentStatus: string
  onSend: (message: string) => void
  onStop: () => void
}

export default function ChatComposer({
  disabled,
  streaming,
  currentStatus,
  onSend,
  onStop,
}: ChatComposerProps) {
  const [value, setValue] = useState('')
  const textareaRef = useRef<HTMLTextAreaElement>(null)
  const fileRef = useRef<HTMLInputElement>(null)
  const [uploading, setUploading] = useState(false)
  const [uploadNote, setUploadNote] = useState('')
  const [uploadError, setUploadError] = useState('')

  async function addKnowledgeFile(file: File | null): Promise<void> {
    if (!file) return
    setUploading(true)
    setUploadError('')
    setUploadNote('')
    try {
      const isPdf = file.name.toLowerCase().endsWith('.pdf')
      if (isPdf) {
        const dataUrl = await new Promise<string>((resolve, reject) => {
          const reader = new FileReader()
          reader.onload = () => resolve(String(reader.result || ''))
          reader.onerror = () => reject(new Error('Could not read the PDF.'))
          reader.readAsDataURL(file)
        })
        const base64 = dataUrl.includes(',') ? dataUrl.split(',')[1] : dataUrl
        const uploaded = await uploadKnowledgeDocument({
          filename: file.name,
          content_base64: base64,
        })
        setUploadNote(
          `Added ${uploaded.title || uploaded.filename} to the agent knowledge base (${uploaded.chunk_count} chunk(s)).`,
        )
      } else {
        const uploaded = await uploadKnowledgeDocument({
          filename: file.name,
          content: await file.text(),
        })
        setUploadNote(
          `Added ${uploaded.title || uploaded.filename} to the agent knowledge base (${uploaded.chunk_count} chunk(s)).`,
        )
      }
    } catch (caught) {
      setUploadError(
        caught instanceof Error ? caught.message : 'Knowledge upload failed.',
      )
    } finally {
      setUploading(false)
      if (fileRef.current) fileRef.current.value = ''
    }
  }

  useEffect(() => {
    const textarea = textareaRef.current
    if (!textarea) return
    textarea.style.height = '0px'
    textarea.style.height = `${Math.min(textarea.scrollHeight, 220)}px`
  }, [value])

  useEffect(() => {
    if (!disabled) textareaRef.current?.focus()
  }, [disabled])

  function submit(): void {
    const message = value.trim()
    if (!message || disabled || streaming) return
    onSend(message)
    setValue('')
  }

  return (
    <div className="composer">
      <form
        className={classNames('composer__frame', streaming && 'is-streaming')}
        onSubmit={(event) => {
          event.preventDefault()
          submit()
        }}
      >
        <label className="visually-hidden" htmlFor="composer-input">
          Message NEXUS
        </label>
        <textarea
          id="composer-input"
          ref={textareaRef}
          className="composer__input"
          value={value}
          rows={1}
          maxLength={MAX_LENGTH}
          placeholder={
            disabled
              ? 'Waiting for the support service…'
              : 'Ask about VPN access or a ticket…'
          }
          disabled={disabled}
          onChange={(event) => setValue(event.target.value)}
          onKeyDown={(event) => {
            if (
              event.key === 'Enter' &&
              !event.shiftKey &&
              !event.nativeEvent.isComposing
            ) {
              event.preventDefault()
              submit()
            }
          }}
        />

        <div className="composer__bar">
          <div className="composer__status" aria-live="polite">
            {streaming ? (
              <>
                <span className="composer__spinner" aria-hidden="true" />
                <span>{currentStatus || 'Working on your request…'}</span>
              </>
            ) : (
              <>
                <span className="composer__hint">
                  <kbd>Enter</kbd> to send
                  <span className="composer__hint-sep">·</span>
                  <kbd>Shift</kbd> + <kbd>Enter</kbd> for a new line
                </span>
              </>
            )}
          </div>

          <div className="composer__actions">
            <input
              ref={fileRef}
              type="file"
              accept={KNOWLEDGE_FILE_TYPES}
              className="visually-hidden"
              aria-label="Add a document to the agent knowledge base"
              onChange={(event) =>
                void addKnowledgeFile(event.target.files?.[0] ?? null)
              }
            />
            <button
              type="button"
              className="composer__button composer__button--attach"
              onClick={() => fileRef.current?.click()}
              disabled={uploading}
              title="Add a document to the agent knowledge base"
              aria-label="Add a document to the agent knowledge base"
            >
              <Icon name="book" size={15} />
              {uploading ? <span>Uploading…</span> : null}
            </button>
            {value.length > 7200 ? (
              <span className="composer__count">
                {value.length.toLocaleString()}/{MAX_LENGTH.toLocaleString()}
              </span>
            ) : null}
            {streaming ? (
              <button
                type="button"
                className="composer__button composer__button--stop"
                onClick={onStop}
              >
                <Icon name="stop" size={14} />
                <span>Stop</span>
              </button>
            ) : (
              <button
                type="submit"
                className="composer__button composer__button--send"
                disabled={disabled || !value.trim()}
                aria-label="Send message"
                title="Send message"
              >
                <Icon name="arrow-up" size={17} />
              </button>
            )}
          </div>
        </div>
      </form>
      {uploadNote ? (
        <p className="composer__knowledge-note" role="status">
          {uploadNote}
        </p>
      ) : null}
      {uploadError ? (
        <p
          className="composer__knowledge-note composer__knowledge-note--error"
          role="alert"
        >
          {uploadError}
        </p>
      ) : null}
      <p className="composer__disclaimer">
        NEXUS can make mistakes. Verify important details before acting.
      </p>
    </div>
  )
}
