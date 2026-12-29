'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { apiRequest, ApiError } from '@/lib/api'
import { pollVideo } from '@/lib/video'
import type { GenerationResponse, VideoRequest } from '@/types'

export type VideoState =
  | { status: 'idle' }
  | { status: 'starting' }
  | { status: 'running'; video: GenerationResponse; startedAt: number }
  | { status: 'done'; video: GenerationResponse }
  | { status: 'error'; code: string; message: string }

function failure(err: unknown): { code: string; message: string } {
  return {
    code: err instanceof ApiError ? err.code : 'UNKNOWN',
    message: err instanceof Error ? err.message : 'Something went wrong. Please try again.',
  }
}

/** Start a video, then fetch it every 5 s until Google has finished it or it failed. */
export function useVideoGeneration(brandId: string) {
  const [state, setState] = useState<VideoState>({ status: 'idle' })
  const stop = useRef<(() => void) | null>(null)
  const run = useRef(0)

  const stopPolling = useCallback(() => {
    stop.current?.()
    stop.current = null
  }, [])

  useEffect(() => stopPolling, [stopPolling])

  const start = useCallback(
    async (body: VideoRequest) => {
      stopPolling()
      const runId = ++run.current
      setState({ status: 'starting' })
      try {
        const video = await apiRequest<GenerationResponse>(`/brands/${brandId}/generate-video`, {
          method: 'POST',
          body: JSON.stringify(body),
        })
        if (run.current !== runId) return
        const startedAt = Date.now()
        setState({ status: 'running', video, startedAt })
        stop.current = pollVideo<GenerationResponse>({
          fetchVideo: () => apiRequest<GenerationResponse>(`/brands/${brandId}/generations/${video.id}`),
          isGone: (err) => err instanceof ApiError && err.code === 'GENERATION_NOT_FOUND',
          onRunning: (latest) => setState({ status: 'running', video: latest, startedAt }),
          onDone: (latest) => setState({ status: 'done', video: latest }),
          onGone: (err) => setState({ status: 'error', ...failure(err) }),
        })
      } catch (err) {
        if (run.current !== runId) return
        setState({ status: 'error', ...failure(err) })
      }
    },
    [brandId, stopPolling],
  )

  const reset = useCallback(() => {
    stopPolling()
    run.current += 1
    setState({ status: 'idle' })
  }, [stopPolling])

  return { state, start, reset }
}
