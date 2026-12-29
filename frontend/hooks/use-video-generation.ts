'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { apiRequest, ApiError } from '@/lib/api'
import { isRunning, VIDEO_POLL_MS } from '@/lib/video'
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
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const run = useRef(0)

  const stopPolling = useCallback(() => {
    if (timer.current) clearTimeout(timer.current)
    timer.current = null
  }, [])

  useEffect(() => stopPolling, [stopPolling])

  const poll = useCallback(
    (id: string, startedAt: number, runId: number) => {
      timer.current = setTimeout(async () => {
        if (run.current !== runId) return
        try {
          const video = await apiRequest<GenerationResponse>(`/brands/${brandId}/generations/${id}`)
          if (run.current !== runId) return
          if (isRunning(video.status)) {
            setState({ status: 'running', video, startedAt })
            poll(id, startedAt, runId)
          } else {
            setState({ status: 'done', video })
          }
        } catch (err) {
          if (run.current !== runId) return
          // A dropped connection isn't the end of the video: keep asking.
          if (err instanceof ApiError && err.code === 'GENERATION_NOT_FOUND') {
            setState({ status: 'error', ...failure(err) })
          } else {
            poll(id, startedAt, runId)
          }
        }
      }, VIDEO_POLL_MS)
    },
    [brandId],
  )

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
        poll(video.id, startedAt, runId)
      } catch (err) {
        if (run.current !== runId) return
        setState({ status: 'error', ...failure(err) })
      }
    },
    [brandId, poll, stopPolling],
  )

  const reset = useCallback(() => {
    stopPolling()
    run.current += 1
    setState({ status: 'idle' })
  }, [stopPolling])

  return { state, start, reset }
}
