import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from './api'
import { pollVideo } from './poll-video'

describe('polling a running video', () => {
  type Video = { id: string; status: 'pending' | 'processing' | 'succeeded' | 'failed' }
  const gone = new ApiError('Not found', 'GENERATION_NOT_FOUND')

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
