import { describe, expect, it } from 'vitest'

import { KIND_TABS, kindTabLabel, tileCaption, tileCornerLabel, tileStyle } from './history'

const video = {
  kind: 'video' as const,
  platform_preset: 'instagram_reel' as const,
  status: 'succeeded' as const,
  length_seconds: 8,
  cost_estimate_usd: 0.56,
}

describe('History tiles', () => {
  it('keeps every tile one row high and in its real shape, on any screen', () => {
    // One row height everywhere: the width follows the shape, so a 9:16 tile stays 240 px
    // tall on a phone rather than growing to the width of the screen.
    expect(tileStyle({ width: 720, height: 1280 }, 240)).toEqual({ width: 135, height: 240 })
    expect(tileStyle({ width: 1280, height: 720 }, 240)).toEqual({ width: 427, height: 240 })
    expect(tileStyle({ width: 1080, height: 1080 }, 240)).toEqual({ width: 240, height: 240 })
  })

  it('labels the corner with the kind and Platform Preset', () => {
    expect(tileCornerLabel(video)).toBe('Video · Instagram Reel')
    expect(tileCornerLabel({ ...video, kind: 'image', platform_preset: 'instagram_post' })).toBe(
      'Image · Instagram Post',
    )
  })

  it('adds length and Cost Estimate to a video, and says when it is running or failed', () => {
    expect(tileCaption(video)).toBe('8 s · ≈ $0.56')
    expect(tileCaption({ ...video, status: 'processing' })).toBe('Making video… usually under a minute')
    expect(tileCaption({ ...video, status: 'pending' })).toBe('Making video… usually under a minute')
    expect(tileCaption({ ...video, status: 'failed' })).toBe('Failed')
    expect(tileCaption({ ...video, kind: 'image', platform_preset: 'instagram_post' })).toBeNull()
  })
})

describe('History kind tabs', () => {
  it('offers Everything, Images and Videos, Everything first', () => {
    expect(KIND_TABS.map((tab) => tab.label)).toEqual(['Everything', 'Images', 'Videos'])
  })

  it('shows how many of each kind there are', () => {
    const counts = { image: 3, video: 2, everything: 5 }

    expect(KIND_TABS.map((tab) => kindTabLabel(tab, counts))).toEqual([
      'Everything 5',
      'Images 3',
      'Videos 2',
    ])
    expect(kindTabLabel(KIND_TABS[0], null)).toBe('Everything')
  })
})
