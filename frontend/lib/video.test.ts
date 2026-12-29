import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import {
  VIDEO_LENGTHS,
  VIDEO_PRESET_ROWS,
  costLabel,
  elapsedLabel,
  isRunning,
  makeVideoLabel,
  pollVideo,
  showsAiStudioLink,
  startImageChoices,
  startImageCropWarning,
  startImageLine,
  startImageLookupFailed,
  videoAccess,
  videoMetaLine,
} from './video'

describe('video lengths and prices', () => {
  it('offers 4, 8 and 12 seconds with the Cost Estimate of each, 8 s first chosen', () => {
    expect(VIDEO_LENGTHS.map((l) => [l.seconds, l.costEstimateUsd])).toEqual([
      [4, 0.28],
      [8, 0.56],
      [12, 0.83],
    ])
  })

  it('says on the button what the video will cost on the Gemini bill', () => {
    expect(makeVideoLabel(8)).toBe('Make video · ≈ $0.56 on your Gemini bill')
    expect(makeVideoLabel(12)).toBe('Make video · ≈ $0.83 on your Gemini bill')
  })

  it('writes a cost with two decimals and the approximate sign', () => {
    expect(costLabel(0.28)).toBe('≈ $0.28')
    expect(costLabel(1.1)).toBe('≈ $1.10')
  })
})

describe('video presets', () => {
  it('puts the 5 vertical presets in one row and the 4 landscape ones in another', () => {
    expect(VIDEO_PRESET_ROWS.map((row) => [row.label, row.presets.length])).toEqual([
      ['Vertical 9:16', 5],
      ['Landscape 16:9', 4],
    ])
  })
})

describe('a Start Image of another shape', () => {
  const vertical = { width: 720, height: 1280 }
  const landscape = { width: 1280, height: 720 }

  it('needs no warning when it has the video shape', () => {
    expect(startImageCropWarning({ width: 1080, height: 1920 }, vertical)).toBeNull()
  })

  it('warns a wider image loses its left and right edges', () => {
    expect(startImageCropWarning({ width: 1080, height: 1080 }, vertical)).toBe(
      "This image isn't 9:16, so its left and right edges will be cut.",
    )
  })

  it('warns a taller image loses its top and bottom', () => {
    expect(startImageCropWarning({ width: 1080, height: 1080 }, landscape)).toBe(
      "This image isn't 16:9, so its top and bottom will be cut.",
    )
  })
})

describe('a running video', () => {
  it('keeps polling while pending or processing, and stops once finished', () => {
    expect(isRunning('pending')).toBe(true)
    expect(isRunning('processing')).toBe(true)
    expect(isRunning('succeeded')).toBe(false)
    expect(isRunning('failed')).toBe(false)
  })

  it('shows the elapsed time as minutes and seconds', () => {
    expect(elapsedLabel(0)).toBe('0:00')
    expect(elapsedLabel(42_400)).toBe('0:42')
    expect(elapsedLabel(125_000)).toBe('2:05')
  })

  it('describes a finished video by size, length, provider and Cost Estimate', () => {
    expect(
      videoMetaLine({ width: 720, height: 1280, length_seconds: 8, cost_estimate_usd: 0.56 }),
    ).toBe('720 × 1280 · 8 s · Gemini · ≈ $0.56')
  })
})

describe('video access on the Brand Gemini key', () => {
  const key = (overrides = {}) => ({
    provider: 'gemini' as const,
    is_active: true,
    no_video_access_at: null,
    ...overrides,
  })

  it('needs an active Gemini key', () => {
    expect(videoAccess([])).toBe('no_key')
    expect(videoAccess([key({ is_active: false })])).toBe('no_key')
    expect(videoAccess([key({ provider: 'openai' })])).toBe('no_key')
  })

  it('is refused while the active key is known to have no video access', () => {
    expect(videoAccess([key({ no_video_access_at: '2026-12-29T10:00:00Z' })])).toBe('no_access')
  })

  it('is open with an active Gemini key not known to lack it', () => {
    expect(videoAccess([key()])).toBe('ok')
  })
})

describe('the Start Image line on a video page', () => {
  it('says a video was made from the prompt alone', () => {
    expect(startImageLine(null, false)).toBe('None, made from the prompt alone')
  })

  it('says when the Start Image has since been deleted', () => {
    expect(startImageLine('img-1', false)).toBe('Made from an image that has since been deleted')
  })

  it('links the Start Image while it exists', () => {
    expect(startImageLine('img-1', true)).toBeNull()
  })

  it('knows the Start Image is deleted when the lookup finds no such Generation', () => {
    expect(startImageLookupFailed('GENERATION_NOT_FOUND')).toBe('deleted')
  })

  it('still links the Start Image when the lookup fails for any other reason', () => {
    expect(startImageLookupFailed('UNKNOWN')).toBe('unchecked')
    expect(startImageLookupFailed('UNAUTHORIZED')).toBe('unchecked')
  })
})

describe('the AI Studio link on a failure', () => {
  it('goes with a Gemini key that has no video access', () => {
    expect(showsAiStudioLink('VIDEO_NOT_AVAILABLE', 'video')).toBe(true)
  })

  it("goes with a video stopped by Google's spending or usage limit", () => {
    expect(showsAiStudioLink('RATE_LIMITED', 'video')).toBe(true)
  })

  it('stays off an image that hit its provider limit, which AI Studio does not set', () => {
    expect(showsAiStudioLink('RATE_LIMITED', 'image')).toBe(false)
  })

  it('stays off every other failure', () => {
    expect(showsAiStudioLink('TIMEOUT', 'video')).toBe(false)
    expect(showsAiStudioLink('CONTENT_POLICY', 'video')).toBe(false)
    expect(showsAiStudioLink('INVALID_KEY', 'image')).toBe(false)
  })
})

describe('the Start Image strip', () => {
  const image = (id: string) => ({
    id,
    kind: 'image' as const,
    status: 'succeeded' as const,
    image_url: `https://storage.test/${id}.png`,
    width: 1080,
    height: 1080,
    prompt_excerpt: `prompt ${id}`,
  })

  it('lists the loaded images newest first, leaving out any without a stored image', () => {
    const gone = { ...image('c'), image_url: null }
    expect(startImageChoices([image('a'), gone, image('b')], null).map((i) => i.id)).toEqual(['a', 'b'])
  })

  it('puts a preselected older image first when it is not among the loaded ones', () => {
    const choices = startImageChoices([image('a'), image('b')], image('old'))
    expect(choices.map((i) => i.id)).toEqual(['old', 'a', 'b'])
  })

  it('lists a preselected image once when a loaded page also has it', () => {
    expect(startImageChoices([image('a'), image('b')], image('b')).map((i) => i.id)).toEqual(['a', 'b'])
  })

  it('leaves out a preselected Generation a video cannot start from', () => {
    const video = { ...image('v'), kind: 'video' as const }
    const failed = { ...image('f'), status: 'failed' as const }
    expect(startImageChoices([image('a')], video).map((i) => i.id)).toEqual(['a'])
    expect(startImageChoices([image('a')], failed).map((i) => i.id)).toEqual(['a'])
  })
})

describe('polling a running video', () => {
  type Video = { id: string; status: 'pending' | 'processing' | 'succeeded' | 'failed' }
  const gone = new Error('not found')

  beforeEach(() => {
    vi.useFakeTimers()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  function start(responses: (Video | Error)[]) {
    const fetchVideo = vi.fn(async () => {
      const next = responses.shift()
      if (!next) throw new Error('no more responses')
      if (next instanceof Error) throw next
      return next
    })
    const events: string[] = []
    const stop = pollVideo<Video>({
      fetchVideo,
      isGone: (err) => err === gone,
      onRunning: (v) => events.push(`running ${v.status}`),
      onDone: (v) => events.push(`done ${v.status}`),
      onGone: () => events.push('gone'),
    })
    return { fetchVideo, events, stop }
  }

  it('asks about the video every 5 seconds until it has finished', async () => {
    const { fetchVideo, events } = start([
      { id: 'v', status: 'pending' },
      { id: 'v', status: 'processing' },
      { id: 'v', status: 'succeeded' },
    ])

    await vi.advanceTimersByTimeAsync(4999)
    expect(fetchVideo).toHaveBeenCalledTimes(0)
    await vi.advanceTimersByTimeAsync(1)
    expect(fetchVideo).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(5000)
    expect(fetchVideo).toHaveBeenCalledTimes(2)
    await vi.advanceTimersByTimeAsync(5000)
    expect(fetchVideo).toHaveBeenCalledTimes(3)
    await vi.advanceTimersByTimeAsync(60_000)
    expect(fetchVideo).toHaveBeenCalledTimes(3)
    expect(events).toEqual(['running pending', 'running processing', 'done succeeded'])
  })

  it('keeps asking after a dropped connection', async () => {
    const { fetchVideo, events } = start([new Error('offline'), { id: 'v', status: 'failed' }])
    await vi.advanceTimersByTimeAsync(10_000)
    expect(fetchVideo).toHaveBeenCalledTimes(2)
    expect(events).toEqual(['done failed'])
  })

  it('stops once the video is gone', async () => {
    const { fetchVideo, events } = start([gone])
    await vi.advanceTimersByTimeAsync(30_000)
    expect(fetchVideo).toHaveBeenCalledTimes(1)
    expect(events).toEqual(['gone'])
  })

  it('asks nothing more once stopped', async () => {
    const { fetchVideo, stop } = start([{ id: 'v', status: 'pending' }])
    await vi.advanceTimersByTimeAsync(5000)
    stop()
    await vi.advanceTimersByTimeAsync(30_000)
    expect(fetchVideo).toHaveBeenCalledTimes(1)
  })

  it('drops an answer that arrives after it was stopped', async () => {
    let answer: (v: Video) => void = () => {}
    const onRunning = vi.fn()
    const stop = pollVideo<Video>({
      fetchVideo: () => new Promise((resolve) => (answer = resolve)),
      isGone: () => false,
      onRunning,
      onDone: onRunning,
      onGone: onRunning,
    })
    await vi.advanceTimersByTimeAsync(5000)
    stop()
    answer({ id: 'v', status: 'pending' })
    await vi.advanceTimersByTimeAsync(10_000)
    expect(onRunning).not.toHaveBeenCalled()
  })
})
