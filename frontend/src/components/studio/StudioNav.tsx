import { classNames } from '../../lib/format'
import { STUDIO_MODULES } from '../../lib/studio'
import type { StudioModuleId } from '../../lib/studio'
import Icon from '../Icon'

interface StudioNavProps {
  activeModule: StudioModuleId
  onSelectModule: (module: StudioModuleId) => void
  collapsed: boolean
  onToggleCollapsed: () => void
}

export default function StudioNav({
  activeModule,
  onSelectModule,
  collapsed,
  onToggleCollapsed,
}: StudioNavProps) {
  return (
    <nav
      id="studio-module-nav"
      className={classNames(
        'studio__nav',
        collapsed && 'studio__nav--collapsed',
      )}
      aria-label="NEXUS Studio modules"
    >
      <div className="studio__nav-head">
        <span className="studio__nav-heading">Modules</span>
        <button
          type="button"
          className="icon-button studio__nav-toggle"
          onClick={onToggleCollapsed}
          aria-label={
            collapsed
              ? 'Expand module navigation'
              : 'Collapse module navigation'
          }
          aria-expanded={!collapsed}
          aria-controls="studio-module-nav"
          title={collapsed ? 'Expand modules' : 'Collapse modules'}
        >
          <Icon
            name={collapsed ? 'chevron-right' : 'chevron-left'}
            size={15}
          />
        </button>
      </div>

      {STUDIO_MODULES.map((module) => {
        const active = module.id === activeModule
        return (
          <button
            type="button"
            className={classNames(
              'studio__nav-item',
              active && 'studio__nav-item--active',
            )}
            key={module.id}
            onClick={() => onSelectModule(module.id)}
            aria-current={active ? 'page' : undefined}
            aria-label={module.label}
            title={`${module.label} — ${module.description}`}
          >
            <span className="studio__nav-icon" aria-hidden="true">
              <Icon name={module.icon} size={15} />
            </span>
            <span className="studio__nav-text">
              <strong>{module.label}</strong>
              <small>{module.description}</small>
            </span>
          </button>
        )
      })}
    </nav>
  )
}
