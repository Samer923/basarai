import { describe, expect, it } from 'vitest'

import {
  EMPTY_STRIP,
  promptExcerpt,
  startImageChoices,
  startImageCropWarning,
  stripHasMore,
  stripWithFailure,
  startImageLine,
  startImageStateFromError,
  stripWithPage,
} from './start-images'

const image = (id: string) => ({
  id,
  kind: 'image' as const,
  status: 'succeeded' as const,
  image_url: `https://storage.test/${id}.png`,
  width: 1080,
  height: 1080,
  prompt_excerpt: `prompt ${id}`,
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

describe('the Start Image strip', () => {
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

describe('paging the Start Image strip', () => {
  it('starts empty, with nothing to ask for until the first page arrives', () => {
    expect(EMPTY_STRIP).toEqual({ images: [], cursor: null, failed: false })
    expect(stripHasMore(EMPTY_STRIP)).toBe(false)
  })

  it('adds each page after the images it already has', () => {
    const first = stripWithPage(EMPTY_STRIP, { items: [image('a')], next_cursor: 'c1' })
    const second = stripWithPage(first, { items: [image('b')], next_cursor: null })

    expect(second.images.map((i) => i.id)).toEqual(['a', 'b'])
    expect(stripHasMore(first)).toBe(true)
    expect(stripHasMore(second)).toBe(false)
  })

  it('keeps what it has when a page fails, and offers to ask again', () => {
    const first = stripWithPage(EMPTY_STRIP, { items: [image('a')], next_cursor: 'c1' })
    const failed = stripWithFailure(first)

    expect(failed.images.map((i) => i.id)).toEqual(['a'])
    expect(failed).toMatchObject({ cursor: 'c1', failed: true })
    expect(stripHasMore(failed)).toBe(true)
  })

  it('still offers to ask again when the very first page fails', () => {
    // Without this the strip would be empty and have no way back: the first page's
    // cursor is null, which is also what "that was the last page" looks like.
    const failed = stripWithFailure(EMPTY_STRIP)

    expect(failed.images).toEqual([])
    expect(stripHasMore(failed)).toBe(true)
  })

  it('clears the failure once a page arrives', () => {
    const retried = stripWithPage(stripWithFailure(EMPTY_STRIP), {
      items: [image('a')],
      next_cursor: null,
    })

    expect(retried).toEqual({ images: [image('a')], cursor: null, failed: false })
    expect(stripHasMore(retried)).toBe(false)
  })
})

describe('a prompt excerpt', () => {
  it('keeps a short prompt whole', () => {
    expect(promptExcerpt('A cat on a skateboard')).toBe('A cat on a skateboard')
  })

  it('cuts a long prompt to the length History shows, ending in an ellipsis', () => {
    const excerpt = promptExcerpt('word '.repeat(60))

    expect(excerpt).toHaveLength(120)
    expect(excerpt.endsWith('…')).toBe(true)
  })
})

describe('the Start Image line on a video page', () => {
  it('says a video was made from the prompt alone', () => {
    expect(startImageLine('none')).toBe('None, made from the prompt alone')
  })

  it('says when the Start Image has since been deleted', () => {
    expect(startImageLine('deleted')).toBe('Made from an image that has since been deleted')
  })

  it('has no line to show while looking, or when the image is linked instead', () => {
    expect(startImageLine('loading')).toBeNull()
    expect(startImageLine('linked')).toBeNull()
  })

  it('knows the Start Image is deleted when the lookup finds no such Generation', () => {
    expect(startImageStateFromError('GENERATION_NOT_FOUND')).toBe('deleted')
  })

  it('still links the Start Image when the lookup fails for any other reason', () => {
    expect(startImageStateFromError('UNKNOWN')).toBe('linked')
    expect(startImageStateFromError('UNAUTHORIZED')).toBe('linked')
  })
})
