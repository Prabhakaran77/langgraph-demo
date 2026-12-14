import { useEffect, useRef, useState } from 'react'

import { classNames } from '../lib/format'
import Icon from './Icon'

const MAX_LENGTH = 8000

interface ChatComposerProps {
  disabled: boolean
  streaming: boolean
  currentStatus: string
  model: string
  onSend: (message: string) => void
  onStop: () => void
}

export default function ChatComposer({
  disabled,
  streaming,
  currentStatus,
  model,
  onSend,
  onStop,
}: ChatComposerProps) {
  const [value, setValue] = useState('')
  const textareaRef = useRef<HTMLTextAreaElement>(null)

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
                {model ? (
                  <span className="composer__model" title="Active model">
                    {model}
                  </span>
                ) : null}
              </>
            )}
          </div>

          <div className="composer__actions">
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
      <p className="composer__disclaimer">
        NEXUS can make mistakes. Verify important details before acting.
      </p>
    </div>
  )
}
