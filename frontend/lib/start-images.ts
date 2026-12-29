import { aspectRatioLabel } from './presets'
import type { GenerationHistoryItem } from '../types'

/** How much of a prompt a tile shows, as the backend's generation_history.py excerpts it. */
export const PROMPT_EXCERPT_LENGTH = 120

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

/** A prompt as a tile's label: the whole prompt, or its first words and an ellipsis. */
export function promptExcerpt(prompt: string): string {
  if (prompt.length <= PROMPT_EXCERPT_LENGTH) return prompt
  return prompt.slice(0, PROMPT_EXCERPT_LENGTH - 1).trimEnd() + '…'
}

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

/** How far the strip has paged through the Brand's images. */
export interface StartImageStrip {
  images: StartImageChoice[]
  /** The cursor the next page needs, or null for the first page and after the last one. */
  cursor: string | null
  /** Whether the last page asked for failed, so the strip offers to ask again. */
  failed: boolean
}

export const EMPTY_STRIP: StartImageStrip = { images: [], cursor: null, failed: false }

/** The strip with a page added after the images it already has. */
export function stripWithPage(
  strip: StartImageStrip,
  page: { items: StartImageChoice[]; next_cursor: string | null },
): StartImageStrip {
  return { images: [...strip.images, ...page.items], cursor: page.next_cursor, failed: false }
}

/** The strip after a page failed: it keeps what it has and remembers to offer another try. */
export function stripWithFailure(strip: StartImageStrip): StartImageStrip {
  return { ...strip, failed: true }
}

/** Whether there is another page to ask for — including a page that failed on the way. */
export function stripHasMore(strip: StartImageStrip): boolean {
  return strip.cursor !== null || strip.failed
}

/** What a video's page shows for its Start Image: the one state it switches on. */
export type StartImageState = 'none' | 'loading' | 'linked' | 'deleted'

/**
 * A failed lookup means the Start Image was deleted only when no such Generation exists.
 * Any other error (offline, server down) still links the image.
 */
export function startImageStateFromError(code: string): Extract<StartImageState, 'deleted' | 'linked'> {
  return code === 'GENERATION_NOT_FOUND' ? 'deleted' : 'linked'
}

/** The Start Image line of a video's page, or null when the page links the image instead. */
export function startImageLine(state: StartImageState): string | null {
  if (state === 'none') return 'None, made from the prompt alone'
  if (state === 'deleted') return 'Made from an image that has since been deleted'
  return null
}
