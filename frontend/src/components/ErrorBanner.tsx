import Icon from './Icon'

interface ErrorBannerProps {
  message: string
  onRetry: () => void
  onDismiss: () => void
  retryDisabled?: boolean
}

export default function ErrorBanner({
  message,
  onRetry,
  onDismiss,
  retryDisabled,
}: ErrorBannerProps) {
  return (
    <div className="error-banner" role="alert">
      <span className="error-banner__icon" aria-hidden="true">
        <Icon name="alert" size={17} />
      </span>
      <div className="error-banner__body">
        <strong>That request did not finish.</strong>
        <p>{message}</p>
      </div>
      <div className="error-banner__actions">
        <button
          type="button"
          className="button button--ghost button--small"
          onClick={onRetry}
          disabled={retryDisabled}
        >
          <Icon name="refresh" size={14} />
          Retry
        </button>
        <button
          type="button"
          className="icon-button icon-button--small"
          onClick={onDismiss}
          aria-label="Dismiss error"
          title="Dismiss"
        >
          <Icon name="close" size={15} />
        </button>
      </div>
    </div>
  )
}
