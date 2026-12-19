import { describe, expect, it } from 'vitest'

import {
  OFFLINE_HASHING_ENABLED,
  VISUAL_LEARNING_ENABLED,
  flagEnabled,
} from './features'

describe('flagEnabled', () => {
  it('accepts explicit truthy configuration values only', () => {
    for (const value of ['1', 'true', 'YES', ' on ']) {
      expect(flagEnabled(value)).toBe(true)
    }
    for (const value of ['0', 'false', 'off', 'no', 'random']) {
      expect(flagEnabled(value)).toBe(false)
    }
  })

  it('uses the fallback for missing values', () => {
    expect(flagEnabled(undefined, false)).toBe(false)
    expect(flagEnabled('', true)).toBe(true)
  })

  it('ships visual learning and offline hashing disabled by default', () => {
    expect(VISUAL_LEARNING_ENABLED).toBe(false)
    expect(OFFLINE_HASHING_ENABLED).toBe(false)
  })
})
