import { useState } from 'react'

/**
 * Copy-to-clipboard button shared by the Studio surfaces.
 *
 * Uses the async Clipboard API when available and falls back to a temporary
 * textarea so copying still works in older browsers and insecure contexts.
 */
export default function CopyButton({
  text,
  label = 'Copy',
}: {
  text: string
  label?: string
}) {
  const [copied, setCopied] = useState(false)

  async function copy(): Promise<void> {
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(text)
      } else {
        const area = document.createElement('textarea')
        area.value = text
        area.style.position = 'fixed'
        area.style.opacity = '0'
        document.body.appendChild(area)
        area.select()
        document.execCommand('copy')
        document.body.removeChild(area)
      }
      setCopied(true)
      window.setTimeout(() => setCopied(false), 1400)
    } catch {
      setCopied(false)
    }
  }

  return (
    <button
      type="button"
      className="studio__button studio__button--ghost studio__button--small"
      onClick={() => void copy()}
    >
      {copied ? 'Copied' : label}
    </button>
  )
}
