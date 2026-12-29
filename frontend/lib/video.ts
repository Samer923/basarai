import { aspectRatioLabel } from './presets'
import type {
  GenerationHistoryItem,
  GenerationKind,
  GenerationStatus,
  ProviderKey,
  VideoPreset,
} from '../types'

/** Google's price for a Gemini Omni video, per second, as the backend's presets.py has it. */
const PRICE_PER_SECOND_USD = 0.0695

export type VideoLength = 4 | 8 | 12

export const VIDEO_LENGTHS: { seconds: VideoLength; costEstimateUsd: number }[] = (
  [4, 8, 12] as const
).map((seconds) => ({
  seconds,
  costEstimateUsd: Math.round(seconds * PRICE_PER_SECOND_USD * 100) / 100,
}))

export const DEFAULT_VIDEO_LENGTH: VideoLength = 8

/** How often the Generate page asks the backend about a running video. */
export const VIDEO_POLL_MS = 5000

export function costEstimate(seconds: number): number {
  return VIDEO_LENGTHS.find((l) => l.seconds === seconds)?.costEstimateUsd ?? 0
}

export function costLabel(usd: number): string {
  return `≈ $${usd.toFixed(2)}`
}

export function makeVideoLabel(seconds: number): string {
  return `Make video · ${costLabel(costEstimate(seconds))} on your Gemini bill`
}

export const VIDEO_PRESET_ROWS: { label: string; presets: VideoPreset[] }[] = [
  {
    label: 'Vertical 9:16',
    presets: ['instagram_reel', 'instagram_story_video', 'tiktok_video', 'youtube_short', 'facebook_story_video'],
  },
  { label: 'Landscape 16:9', presets: ['youtube_video', 'facebook_video', 'linkedin_video', 'x_video'] },
]

interface Size {
  width: number
  height: number
}

/** What a Start Image of another shape loses when Google center-crops it to the video's shape. */
export function startImageCropWarning(image: Size, video: Size): string | null {
  const imageRatio = image.width / image.height
  const videoRatio = video.width / video.height
  if (Math.abs(imageRatio - videoRatio) < 0.01) return null
  const shape = aspectRatioLabel(video.width, video.height)
  const lost = imageRatio > videoRatio ? 'its left and right edges' : 'its top and bottom'
  return `This image isn't ${shape}, so ${lost} will be cut.`
}

/** An image a video can start from, as the Start Image strip shows it. */
export type StartImageChoice = Pick<
  GenerationHistoryItem,
  'id' | 'kind' | 'status' | 'image_url' | 'width' | 'height' | 'prompt_excerpt'
>

/**
 * The Start Image strip's images: the loaded pages, plus a preselected image that is not
 * among them (an older one chosen with "Make a video from this"), first so it shows as chosen.
 */
export function startImageChoices(
  loaded: StartImageChoice[],
  preselected: StartImageChoice | null,
): StartImageChoice[] {
  const usable = (image: StartImageChoice) => image.kind === 'image' && image.status === 'succeeded' && Boolean(image.image_url)
  const choices = loaded.filter(usable)
  if (!preselected || !usable(preselected) || choices.some((image) => image.id === preselected.id)) {
    return choices
  }
  return [preselected, ...choices]
}

export function isRunning(status: GenerationStatus): boolean {
  return status === 'pending' || status === 'processing'
}

export function elapsedLabel(ms: number): string {
  const total = Math.floor(ms / 1000)
  const minutes = Math.floor(total / 60)
  const seconds = total % 60
  return `${minutes}:${String(seconds).padStart(2, '0')}`
}

export function videoMetaLine(video: {
  width: number
  height: number
  length_seconds: number | null
  cost_estimate_usd: number | null
}): string {
  const parts = [`${video.width} × ${video.height}`]
  if (video.length_seconds) parts.push(`${video.length_seconds} s`)
  parts.push('Gemini')
  if (video.cost_estimate_usd != null) parts.push(costLabel(video.cost_estimate_usd))
  return parts.join(' · ')
}

export type VideoAccess = 'ok' | 'no_key' | 'no_access'

/** Whether the Brand's active Gemini key can make videos, as far as Basar knows. */
export function videoAccess(
  keys: Pick<ProviderKey, 'provider' | 'is_active' | 'no_video_access_at'>[],
): VideoAccess {
  const gemini = keys.find((k) => k.provider === 'gemini' && k.is_active)
  if (!gemini) return 'no_key'
  return gemini.no_video_access_at ? 'no_access' : 'ok'
}

/** What a video's page knows about its Start Image once looking it up has finished. */
export type StartImageLookup = 'exists' | 'deleted' | 'unchecked'

/**
 * A failed Start Image lookup means deleted only when no such Generation exists. Any other
 * error (offline, server down) leaves it unchecked, and the page links the image anyway.
 */
export function startImageLookupFailed(code: string): Exclude<StartImageLookup, 'exists'> {
  return code === 'GENERATION_NOT_FOUND' ? 'deleted' : 'unchecked'
}

/** The Start Image line of a video's page, or null when the image exists and is linked instead. */
export function startImageLine(startImageId: string | null, startImageExists: boolean): string | null {
  if (!startImageId) return 'None, made from the prompt alone'
  return startImageExists ? null : 'Made from an image that has since been deleted'
}

/** Whether a failure links to AI Studio: only where the fix is a Gemini key's video billing or limit. */
export function showsAiStudioLink(code: string, kind: GenerationKind): boolean {
  if (code === 'VIDEO_NOT_AVAILABLE') return true
  return code === 'RATE_LIMITED' && kind === 'video'
}

interface VideoPoll<T> {
  fetchVideo: () => Promise<T>
  /** Whether an error means the video no longer exists, so asking again is pointless. */
  isGone: (err: unknown) => boolean
  onRunning: (video: T) => void
  onDone: (video: T) => void
  onGone: (err: unknown) => void
}

/**
 * Asks about a running video every VIDEO_POLL_MS until Google has finished it, failed it or
 * it is gone. A dropped connection isn't the end of the video, so other errors ask again.
 * Returns a stop function; nothing is reported after it is called.
 */
export function pollVideo<T extends { status: GenerationStatus }>({
  fetchVideo,
  isGone,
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
