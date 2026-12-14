import type { Plan } from '../api/types'
import Icon from './Icon'

export default function PlanView({ plan }: { plan: Plan }) {
  const tasks = Array.isArray(plan.tasks) ? plan.tasks : []
  if (!tasks.length) return null

  return (
    <details className="plan">
      <summary className="plan__summary">
        <span className="plan__glyph" aria-hidden="true">
          <Icon name="spark" size={14} />
        </span>
        <span className="plan__title">Approach</span>
        <span className="plan__count">
          {tasks.length} {tasks.length === 1 ? 'step' : 'steps'}
        </span>
        <Icon name="chevron-down" size={15} className="plan__chevron" />
      </summary>
      <div className="plan__body">
        {plan.goal ? <p className="plan__goal">{plan.goal}</p> : null}
        <ol className="plan__tasks">
          {tasks.map((task, index) => (
            <li key={`${task.step ?? index}-${task.description ?? ''}`}>
              <span className="plan__step">{task.step ?? index + 1}</span>
              <span className="plan__description">
                {task.description || 'Next step'}
                {task.tool_hint ? (
                  <span className="plan__tool">{task.tool_hint}</span>
                ) : null}
              </span>
            </li>
          ))}
        </ol>
      </div>
    </details>
  )
}
