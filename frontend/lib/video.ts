import type {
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
