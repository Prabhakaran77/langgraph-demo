import { useEffect, useMemo, useState } from 'react'
import type { ReactNode } from 'react'

import { classNames } from '../../../lib/format'
import { useReducedMotion } from './useReducedMotion'

export type ConceptModeId = 'watch' | 'explore' | 'experiment'

export interface WatchStep {
  title: string
  detail: string
  visual: ReactNode
}

export interface ConceptModes {
  watch?: {
    steps: WatchStep[]
    note?: string
  }
  explore?: {
    controls?: ReactNode
    visual: ReactNode
    note?: string
  }
  experiment?: {
    content: ReactNode
    note?: string
  }
}

const MODE_LABELS: Record<ConceptModeId, { label: string; hint: string }> = {
  watch: {
    label: 'Watch',
    hint: 'Step through a short animated explanation.',
  },
  explore: {
    label: 'Explore',
    hint: 'Adjust the parameters and see the concept change.',
  },
  experiment: {
    label: 'Experiment',
    hint: 'Connect the idea to real backend output.',
  },
}

function availableModes(modes: ConceptModes): ConceptModeId[] {
  return (['watch', 'explore', 'experiment'] as ConceptModeId[]).filter(
    (mode) => modes[mode] !== undefined,
  )
}

export default function ConceptPlayer({
  title,
  subtitle,
  modes,
  initialMode,
  testId = 'concept-player',
}: {
  title: string
  subtitle: string
  modes: ConceptModes
  initialMode?: ConceptModeId
  testId?: string
}) {
  const available = useMemo(() => availableModes(modes), [modes])
  const [mode, setMode] = useState<ConceptModeId>(
    initialMode && available.includes(initialMode)
      ? initialMode
      : (available[0] ?? 'watch'),
  )
  const [stepIndex, setStepIndex] = useState(0)
  const [playing, setPlaying] = useState(false)
  const reducedMotion = useReducedMotion()
  const steps = modes.watch?.steps ?? []
  const currentStep = steps[Math.min(stepIndex, Math.max(0, steps.length - 1))]
  const effectivePlaying = playing && !reducedMotion

  useEffect(() => {
    if (!playing || reducedMotion) return
    const timer = window.setTimeout(() => {
      setStepIndex((current) => {
        if (current >= steps.length - 1) {
          setPlaying(false)
          return current
        }
        return current + 1
      })
    }, 1800)
    return () => window.clearTimeout(timer)
  }, [playing, stepIndex, steps.length, reducedMotion])

  function selectMode(next: ConceptModeId): void {
    setMode(next)
    setPlaying(false)
  }

  function replay(): void {
    setStepIndex(0)
    setPlaying(false)
  }

  function previous(): void {
    setStepIndex((current) => Math.max(0, current - 1))
    setPlaying(false)
  }

  function next(): void {
    setStepIndex((current) => Math.min(steps.length - 1, current + 1))
    setPlaying(false)
  }

  function togglePlay(): void {
    if (!steps.length) return
    if (reducedMotion) {
      next()
      return
    }
    if (playing) {
      setPlaying(false)
      return
    }
    if (stepIndex >= steps.length - 1) setStepIndex(0)
    setPlaying(true)
  }

  return (
    <section
      className="learn-panel concept-player"
      aria-label={title}
      data-testid={testId}
    >
      <header className="concept-player__head">
        <div>
          <p className="learn-kicker">Visual concept</p>
          <h3>{title}</h3>
          <p>{subtitle}</p>
        </div>
        <div
          className="concept-player__tabs"
          role="tablist"
          aria-label={`${title} modes`}
        >
          {available.map((id) => (
            <button
              type="button"
              role="tab"
              key={id}
              aria-selected={mode === id}
              className={classNames(
                'concept-player__tab',
                mode === id && 'concept-player__tab--active',
              )}
              onClick={() => selectMode(id)}
              title={MODE_LABELS[id].hint}
            >
              {MODE_LABELS[id].label}
            </button>
          ))}
        </div>
      </header>

      {mode === 'watch' && currentStep ? (
        <>
          <div className="concept-player__stage" aria-live="polite">
            <div className="concept-player__visual" key={stepIndex}>
              {currentStep.visual}
            </div>
            <div className="concept-player__explain">
              <span className="concept-player__counter">
                Step {stepIndex + 1} of {steps.length}
              </span>
              <strong>{currentStep.title}</strong>
              <p>{currentStep.detail}</p>
            </div>
          </div>
          <div className="concept-player__controls">
            <button
              type="button"
              className="studio__button studio__button--ghost studio__button--small"
              onClick={previous}
              disabled={stepIndex === 0}
            >
              ← Previous
            </button>
            <button
              type="button"
              className="studio__button studio__button--small"
              onClick={togglePlay}
              aria-pressed={effectivePlaying}
              title={
                reducedMotion
                  ? 'Reduced motion is enabled; this advances one step.'
                  : undefined
              }
            >
              {effectivePlaying ? 'Pause' : reducedMotion ? 'Next step' : 'Play'}
            </button>
            <button
              type="button"
              className="studio__button studio__button--ghost studio__button--small"
              onClick={next}
              disabled={stepIndex >= steps.length - 1}
            >
              Next →
            </button>
            <button
              type="button"
              className="studio__button studio__button--ghost studio__button--small"
              onClick={replay}
            >
              Replay
            </button>
            <div
              className="concept-player__dots"
              role="group"
              aria-label="Animation steps"
            >
              {steps.map((step, index) => (
                <button
                  type="button"
                  key={step.title}
                  className={classNames(
                    'concept-player__dot',
                    index === stepIndex && 'concept-player__dot--active',
                    index < stepIndex && 'concept-player__dot--done',
                  )}
                  aria-label={`Go to step ${index + 1}: ${step.title}`}
                  aria-pressed={index === stepIndex}
                  onClick={() => {
                    setStepIndex(index)
                    setPlaying(false)
                  }}
                />
              ))}
            </div>
          </div>
          {modes.watch?.note ? (
            <p className="studio__muted">{modes.watch.note}</p>
          ) : null}
          {reducedMotion ? (
            <p className="studio__muted">
              Reduced motion is enabled, so steps change without autoplay.
            </p>
          ) : null}
        </>
      ) : null}

      {mode === 'explore' && modes.explore ? (
        <>
          {modes.explore.controls ? (
            <div className="concept-player__controls">
              {modes.explore.controls}
            </div>
          ) : null}
          <div className="concept-player__stage">
            <div className="concept-player__visual">
              {modes.explore.visual}
            </div>
          </div>
          {modes.explore.note ? (
            <p className="studio__muted">{modes.explore.note}</p>
          ) : null}
        </>
      ) : null}

      {mode === 'experiment' && modes.experiment ? (
        <>
          <div className="concept-player__experiment">
            {modes.experiment.content}
          </div>
          {modes.experiment.note ? (
            <p className="studio__muted">{modes.experiment.note}</p>
          ) : null}
        </>
      ) : null}
    </section>
  )
}
