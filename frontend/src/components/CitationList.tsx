import type { Citation } from '../api/types'
import { formatScore } from '../lib/format'
import Icon from './Icon'

function location(citation: Citation): string {
  return [
    citation.section,
    citation.page ? `p. ${citation.page}` : '',
    citation.version ? `v${citation.version}` : '',
  ]
    .filter(Boolean)
    .join(' · ')
}

export default function CitationList({
  citations,
}: {
  citations: Citation[]
}) {
  if (!citations.length) return null

  return (
    <section className="citations" aria-label="Sources">
      <h3 className="citations__title">
        <Icon name="book" size={15} />
        Sources
      </h3>
      <ul className="citations__list">
        {citations.map((citation) => (
          <li
            className="citation"
            key={citation.chunk_id || citation.document_id}
          >
            <div className="citation__head">
              <span className="citation__title">{citation.title}</span>
              {typeof citation.score === 'number' ? (
                <span className="citation__score">
                  {formatScore(citation.score)}
                </span>
              ) : null}
            </div>
            {location(citation) ? (
              <div className="citation__meta">{location(citation)}</div>
            ) : null}
            {citation.snippet ? (
              <blockquote className="citation__snippet">
                {citation.snippet}
              </blockquote>
            ) : null}
          </li>
        ))}
      </ul>
    </section>
  )
}
