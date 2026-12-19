import { classNames } from '../lib/format'
import type { Theme } from '../lib/theme'
import Icon from './Icon'
import type { IconName } from './Icon'

const THEME_OPTIONS: Array<{ value: Theme; label: string; icon: IconName }> = [
  { value: 'light', label: 'Light', icon: 'sun' },
  { value: 'dark', label: 'Dark', icon: 'moon' },
]

interface ThemeToggleProps {
  theme: Theme
  onChange: (theme: Theme) => void
  variant?: 'compact' | 'sidebar'
}

export default function ThemeToggle({
  theme,
  onChange,
  variant = 'compact',
}: ThemeToggleProps) {
  return (
    <div
      className={classNames(
        'theme-toggle',
        variant === 'sidebar' && 'theme-toggle--sidebar',
      )}
      role="group"
      aria-label="Color theme"
    >
      {variant === 'sidebar' ? (
        <span className="theme-toggle__label">Appearance</span>
      ) : null}
      <div className="theme-toggle__options">
        {THEME_OPTIONS.map((option) => {
          const active = theme === option.value
          return (
            <button
              key={option.value}
              type="button"
              className={classNames(
                'theme-toggle__option',
                active && 'theme-toggle__option--active',
              )}
              onClick={() => onChange(option.value)}
              aria-label={`${option.label} theme`}
              aria-pressed={active}
              title={`${option.label} theme`}
            >
              <Icon name={option.icon} size={14} />
              <span className="theme-toggle__text">{option.label}</span>
            </button>
          )
        })}
      </div>
    </div>
  )
}
