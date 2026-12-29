import { ApiError } from './api'
import { VIDEO_POLL_MS, isRunning } from './video'
import type { GenerationStatus } from '../types'

interface VideoPoll<T> {
  fetchVideo: () => Promise<T>
  onRunning: (video: T) => void
  onDone: (video: T) => void
  onGone: (err: unknown) => void
}

/** A deleted video is gone for good, so asking about it again is pointless. */
function isGone(err: unknown): boolean {
  return err instanceof ApiError && err.code === 'GENERATION_NOT_FOUND'
}

/**
 * Asks about a running video every VIDEO_POLL_MS until Google has finished it, failed it or
 * it is gone. A dropped connection isn't the end of the video, so other errors ask again.
 * Returns a stop function; nothing is reported after it is called.
 */
export function pollVideo<T extends { status: GenerationStatus }>({
  fetchVideo,
  onRunning,
  onDone,
  onGone,
}: VideoPoll<T>): () => void {
  let stopped = false
  let timer: ReturnType<typeof setTimeout> | null = null

  function next() {
    timer = setTimeout(async () => {
      try {
        const video = await fetchVideo()
        if (stopped) return
        if (isRunning(video.status)) {
          onRunning(video)
          next()
        } else {
          onDone(video)
        }
      } catch (err) {
        if (stopped) return
        if (isGone(err)) onGone(err)
        else next()
      }
    }, VIDEO_POLL_MS)
  }

  next()
  return () => {
    stopped = true
    if (timer) clearTimeout(timer)
  }
}
