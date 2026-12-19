import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import ConceptPlayer from './ConceptPlayer'
import type { ConceptModes } from './ConceptPlayer'

const MODES: ConceptModes = {
  watch: {
    steps: [
      {
        title: 'First step',
        detail: 'First detail',
        visual: createElement('div', null, 'visual-one'),
      },
      {
        title: 'Second step',
        detail: 'Second detail',
        visual: createElement('div', null, 'visual-two'),
      },
    ],
    note: 'watch note',
  },
  explore: {
    controls: createElement('button', null, 'explore-control'),
    visual: createElement('div', null, 'explore-visual'),
    note: 'explore note',
  },
  experiment: {
    content: createElement('div', null, 'experiment-content'),
    note: 'experiment note',
  },
}

function render(initialMode?: 'watch' | 'explore' | 'experiment', modes = MODES): string {
  return renderToStaticMarkup(
    createElement(ConceptPlayer, {
      title: 'Concept title',
      subtitle: 'Concept subtitle',
      modes,
      initialMode,
    }),
  )
}

describe('ConceptPlayer', () => {
  it('starts on Watch with no autoplay and full step controls', () => {
    const html = render()

    expect(html).toContain('Watch')
    expect(html).toContain('Explore')
    expect(html).toContain('Experiment')
    expect(html).toContain('Step 1 of 2')
    expect(html).toContain('First step')
    expect(html).toContain('First detail')
    expect(html).toContain('visual-one')
    expect(html).not.toContain('visual-two')
    expect(html).toContain('Play')
    expect(html).not.toContain('>Pause<')
    expect(html).toContain('Replay')
    expect(html).toContain('Next →')
    expect(html).toContain('← Previous')
    expect(html).toContain('watch note')
    expect(html.match(/Go to step/g) ?? []).toHaveLength(2)
  })

  it('renders Explore controls and visuals when selected', () => {
    const html = render('explore')

    expect(html).toContain('explore-control')
    expect(html).toContain('explore-visual')
    expect(html).toContain('explore note')
    expect(html).not.toContain('Step 1 of 2')
  })

  it('renders Experiment content when selected', () => {
    const html = render('experiment')

    expect(html).toContain('experiment-content')
    expect(html).toContain('experiment note')
    expect(html).not.toContain('explore-control')
  })

  it('hides modes that were not provided', () => {
    const html = render(undefined, { watch: MODES.watch })

    expect(html).toContain('Watch')
    expect(html).not.toContain('>Explore<')
    expect(html).not.toContain('>Experiment<')
  })
})
