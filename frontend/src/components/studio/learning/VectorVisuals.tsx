import { classNames } from '../../../lib/format'

export function ConceptVectorBars({
  values,
  limit = 16,
}: {
  values: number[]
  limit?: number
}) {
  const shown = values.slice(0, limit)
  const peak = Math.max(...shown.map((value) => Math.abs(value)), 0.0001)
  return (
    <div className="embed-vector-bars">
      {shown.map((value, index) => (
        <div
          className="embed-vector-bar"
          key={index}
          title={`Dimension ${index}: ${value}`}
        >
          <span className="embed-vector-bar__index">{index}</span>
          <div className="embed-vector-bar__track">
            <span
              className={classNames(
                'embed-vector-bar__fill',
                value < 0 && 'embed-vector-bar__fill--negative',
              )}
              style={{ width: `${Math.min(100, (Math.abs(value) / peak) * 100)}%` }}
            />
          </div>
          <code>{value.toFixed(6)}</code>
        </div>
      ))}
    </div>
  )
}

export function ConceptVectorGrid({
  values,
  label,
}: {
  values: number[]
  label: string
}) {
  return (
    <div className="learn-vector-grid" aria-label={label}>
      {values.map((value, index) => (
        <span className="learn-vector-cell" key={index}>
          <em>{index}</em>
          <code>{value}</code>
        </span>
      ))}
    </div>
  )
}
