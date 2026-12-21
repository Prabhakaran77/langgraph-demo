import { describe, expect, it } from 'vitest'

import { readStageState, writeStageState } from './stageState'
import type { StageStorage } from './stageState'

function memoryStorage(): StageStorage {
  const values = new Map<string, string>()
  return {
    getItem: (key) => values.get(key) ?? null,
    setItem: (key, value) => {
      values.set(key, value)
    },
    removeItem: (key) => {
      values.delete(key)
    },
  }
}

describe('stage state', () => {
  it('round-trips navigation state', () => {
    const storage = memoryStorage()
    writeStageState('rag', { stage: 'embedding', documentId: 'doc-1' }, storage)
    expect(readStageState('rag', storage)).toEqual({
      stage: 'embedding',
      documentId: 'doc-1',
    })
  })

  it('clears state and tolerates missing or corrupt storage', () => {
    const storage = memoryStorage()
    writeStageState('rag', { stage: 'vector' }, storage)
    writeStageState('rag', null, storage)
    expect(readStageState('rag', storage)).toBeNull()

    storage.setItem('nexus:workflow:broken', '{not json')
    expect(readStageState('broken', storage)).toBeNull()
    expect(readStageState('rag', null)).toBeNull()
  })

  it('keeps independent workflow sessions isolated', () => {
    const storage = memoryStorage()
    writeStageState('retrieval:doc-1', { query: 'first' }, storage)
    writeStageState('retrieval:doc-2', { query: 'second' }, storage)
    expect(readStageState('retrieval:doc-1', storage)).toEqual({
      query: 'first',
    })
    expect(readStageState('retrieval:doc-2', storage)).toEqual({
      query: 'second',
    })
  })
})
