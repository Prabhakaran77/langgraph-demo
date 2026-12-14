import Icon from './Icon'

const FALLBACK_EXAMPLES = [
  'How do I install the VPN client on Windows?',
  'My VPN keeps disconnecting after I connect. What should I check?',
  'I keep getting error 809 when connecting. Help me troubleshoot it.',
  'I need a support ticket for a VPN problem that will not go away.',
]

interface WelcomeStateProps {
  examples: string[]
  onExample: (prompt: string) => void
  disabled?: boolean
}

export default function WelcomeState({
  examples,
  onExample,
  disabled,
}: WelcomeStateProps) {
  const prompts = (examples.length ? examples : FALLBACK_EXAMPLES).slice(0, 4)

  return (
    <section className="welcome">
      <div className="welcome__glow" aria-hidden="true" />
      <div className="welcome__hero">
        <span className="welcome__mark" aria-hidden="true">
          <Icon name="logo" size={26} />
        </span>
        <p className="welcome__eyebrow">NEXUS · VPN &amp; IT support</p>
        <h1>Support that shows its work.</h1>
        <p className="welcome__lede">
          Ask about VPN setup, access, or tickets. NEXUS searches the knowledge
          base, uses approved tools, and tells you when an answer is verified.
        </p>
        <div className="welcome__capabilities">
          <span>
            <Icon name="book" size={14} /> Grounded answers
          </span>
          <span>
            <Icon name="shield" size={14} /> Verification built in
          </span>
          <span>
            <Icon name="wrench" size={14} /> Tool-backed actions
          </span>
        </div>
      </div>

      <div className="welcome__examples">
        <p className="welcome__examples-label">Try a request</p>
        <div className="welcome__grid">
          {prompts.map((prompt, index) => (
            <button
              type="button"
              className="example-card"
              key={`${index}-${prompt}`}
              onClick={() => onExample(prompt)}
              disabled={disabled}
            >
              <span className="example-card__index" aria-hidden="true">
                {String(index + 1).padStart(2, '0')}
              </span>
              <span className="example-card__text">{prompt}</span>
              <Icon
                name="arrow-up-right"
                size={15}
                className="example-card__arrow"
              />
            </button>
          ))}
        </div>
      </div>

      <p className="welcome__footnote">
        <Icon name="lock" size={13} />
        Demo environment. Conversations reset when the server restarts.
      </p>
    </section>
  )
}
