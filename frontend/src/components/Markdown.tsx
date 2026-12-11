import type { ReactNode } from 'react'
import { Fragment } from 'react'

import { safeExternalUrl } from '../lib/format'

const INLINE_TOKEN =
  /(`[^`]+`|\*\*[^*]+\*\*|\*[^*\n]+\*|\[[^\]]+\]\([^)\s]+\))/g

function renderInline(text: string, keyPrefix: string): ReactNode[] {
  const nodes: ReactNode[] = []
  let lastIndex = 0
  let tokenIndex = 0
  let match: RegExpExecArray | null

  INLINE_TOKEN.lastIndex = 0
  while ((match = INLINE_TOKEN.exec(text)) !== null) {
    if (match.index > lastIndex) {
      nodes.push(text.slice(lastIndex, match.index))
    }
    const token = match[0]
    const key = `${keyPrefix}-${tokenIndex}`
    tokenIndex += 1

    if (token.startsWith('`') && token.endsWith('`')) {
      nodes.push(<code key={key}>{token.slice(1, -1)}</code>)
    } else if (token.startsWith('**') && token.endsWith('**')) {
      nodes.push(<strong key={key}>{token.slice(2, -2)}</strong>)
    } else if (token.startsWith('*') && token.endsWith('*')) {
      nodes.push(<em key={key}>{token.slice(1, -1)}</em>)
    } else {
      const link = /^\[([^\]]+)\]\(([^)]+)\)$/.exec(token)
      const href = link ? safeExternalUrl(link[2]) : null
      if (link && href) {
        nodes.push(
          <a key={key} href={href} target="_blank" rel="noreferrer noopener">
            {link[1]}
            <span className="visually-hidden"> (opens in a new tab)</span>
          </a>,
        )
      } else {
        nodes.push(link ? link[1] : token)
      }
    }
    lastIndex = match.index + token.length
  }

  if (lastIndex < text.length) nodes.push(text.slice(lastIndex))
  return nodes
}

function isBlockStart(line: string): boolean {
  return (
    /^ {0,3}#{1,3}\s+/.test(line) ||
    /^ {0,3}([-*_])\1{2,}\s*$/.test(line) ||
    /^ {0,3}>\s?/.test(line) ||
    /^ {0,3}[-*]\s+/.test(line) ||
    /^ {0,3}\d+[.)]\s+/.test(line) ||
    /^ {0,3}```/.test(line)
  )
}

export default function Markdown({ text }: { text: string }) {
  const lines = String(text ?? '')
    .replace(/\r\n?/g, '\n')
    .split('\n')
  const blocks: ReactNode[] = []
  let index = 0

  while (index < lines.length) {
    const line = lines[index]
    if (!line.trim()) {
      index += 1
      continue
    }

    const fence = /^ {0,3}```[^\n`]*$/.exec(line)
    if (fence) {
      const code: string[] = []
      index += 1
      while (index < lines.length && !/^ {0,3}```\s*$/.test(lines[index])) {
        code.push(lines[index])
        index += 1
      }
      if (index < lines.length) index += 1
      blocks.push(
        <pre key={`code-${index}`} className="markdown-code">
          <code>{code.join('\n')}</code>
        </pre>,
      )
      continue
    }

    const heading = /^ {0,3}(#{1,3})\s+(.*)$/.exec(line)
    if (heading) {
      const depth = heading[1].length
      const content = renderInline(heading[2].replace(/\s+#+\s*$/, ''), `h${index}`)
      if (depth === 1) blocks.push(<h3 key={`h-${index}`}>{content}</h3>)
      else if (depth === 2) blocks.push(<h4 key={`h-${index}`}>{content}</h4>)
      else blocks.push(<h5 key={`h-${index}`}>{content}</h5>)
      index += 1
      continue
    }

    if (/^ {0,3}([-*_])\1{2,}\s*$/.test(line)) {
      blocks.push(<hr key={`hr-${index}`} />)
      index += 1
      continue
    }

    if (/^ {0,3}>\s?/.test(line)) {
      const quote: string[] = []
      while (index < lines.length && /^ {0,3}>\s?/.test(lines[index])) {
        quote.push(lines[index].replace(/^ {0,3}>\s?/, ''))
        index += 1
      }
      blocks.push(
        <blockquote key={`quote-${index}`}>
          {renderInline(quote.join(' '), `quote-${index}`)}
        </blockquote>,
      )
      continue
    }

    if (/^ {0,3}[-*]\s+/.test(line)) {
      const items: string[] = []
      while (index < lines.length && /^ {0,3}[-*]\s+/.test(lines[index])) {
        items.push(lines[index].replace(/^ {0,3}[-*]\s+/, ''))
        index += 1
      }
      blocks.push(
        <ul key={`ul-${index}`}>
          {items.map((item, itemIndex) => (
            <li key={`li-${itemIndex}`}>
              {renderInline(item, `ul-${index}-${itemIndex}`)}
            </li>
          ))}
        </ul>,
      )
      continue
    }

    if (/^ {0,3}\d+[.)]\s+/.test(line)) {
      const items: string[] = []
      while (index < lines.length && /^ {0,3}\d+[.)]\s+/.test(lines[index])) {
        items.push(lines[index].replace(/^ {0,3}\d+[.)]\s+/, ''))
        index += 1
      }
      blocks.push(
        <ol key={`ol-${index}`}>
          {items.map((item, itemIndex) => (
            <li key={`li-${itemIndex}`}>
              {renderInline(item, `ol-${index}-${itemIndex}`)}
            </li>
          ))}
        </ol>,
      )
      continue
    }

    const paragraph: string[] = []
    while (
      index < lines.length &&
      lines[index].trim() &&
      !isBlockStart(lines[index])
    ) {
      paragraph.push(lines[index].trim())
      index += 1
    }
    if (!paragraph.length) {
      blocks.push(
        <p key={`p-${index}`}>{renderInline(line.trim(), `p-${index}`)}</p>,
      )
      index += 1
      continue
    }
    blocks.push(
      <p key={`p-${index}`}>
        {renderInline(paragraph.join(' '), `p-${index}`)}
      </p>,
    )
  }

  return <Fragment>{blocks}</Fragment>
}
