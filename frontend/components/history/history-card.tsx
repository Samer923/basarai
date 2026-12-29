'use client'

import { useEffect, useRef, useState } from 'react'
import Link from 'next/link'
import { Loader2, TriangleAlert } from 'lucide-react'
import type { GenerationHistoryItem } from '@/types'
import type { DeleteGenerationOutcome } from '@/hooks/use-delete-generation'
import { TILE_ROW_HEIGHT, tileCaption, tileCornerLabel, tileWidth } from '@/lib/history'
import { isRunning } from '@/lib/video'
import { DeleteGenerationDialog } from './delete-generation-dialog'

interface HistoryCardProps {
  item: GenerationHistoryItem
  brandId: string
  search?: string
  onDelete: (id: string) => Promise<DeleteGenerationOutcome>
}

function prefersReducedMotion(): boolean {
  return typeof window !== 'undefined' && window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

/** A muted, looping clip that plays only while on screen; reduced-motion users see its first frame. */
function TileVideo({ src, poster, label }: { src: string; poster: string | null; label: string }) {
  const ref = useRef<HTMLVideoElement>(null)
  const [still, setStill] = useState(true)

  useEffect(() => {
    const video = ref.current
    if (!video) return
    if (prefersReducedMotion()) return
    setStill(false)
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting) video.play().catch(() => {})
        else video.pause()
      },
      { threshold: 0.5 },
    )
    observer.observe(video)
    return () => observer.disconnect()
  }, [])

  return (
    <video
      ref={ref}
      src={still ? undefined : src}
      poster={poster ?? undefined}
      aria-label={label}
      muted
      loop
      playsInline
      preload="none"
      className="h-full w-full object-cover"
    />
  )
}

export function HistoryCard({ item, brandId, search, onDelete }: HistoryCardProps) {
  const href = `/${brandId}/history/${item.id}${search ? `?${search}` : ''}`
  const [dialogOpen, setDialogOpen] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState<string | null>(null)
  const [imageUnavailable, setImageUnavailable] = useState(false)
  const running = isRunning(item.status)
  const failed = item.status === 'failed'
  const caption = tileCaption(item)
  const width = tileWidth(item, TILE_ROW_HEIGHT)

  async function handleConfirmDelete() {
    setDeleting(true)
    setDeleteError(null)
    try {
      const outcome = await onDelete(item.id)
      if (!outcome.ok) {
        setDeleteError(outcome.message ?? 'Failed to delete. Please try again.')
      } else {
        setDialogOpen(false)
      }
    } catch (err) {
      setDeleteError(err instanceof Error ? err.message : 'Failed to delete. Please try again.')
    } finally {
      setDeleting(false)
    }
  }

  let media: React.ReactNode
  if (item.kind === 'video' && item.video_url) {
    media = <TileVideo src={item.video_url} poster={item.poster_url} label={item.prompt_excerpt} />
  } else if (item.kind === 'image' && item.image_url && !imageUnavailable) {
    media = (
      // eslint-disable-next-line @next/next/no-img-element
      <img
        src={item.image_url}
        alt={item.prompt_excerpt}
        className="h-full w-full object-cover"
        onError={() => setImageUnavailable(true)}
      />
    )
  } else {
    media = (
      <div className="flex h-full w-full flex-col items-center justify-center gap-2 p-3 text-center">
        {running ? (
          <Loader2 className="h-5 w-5 animate-spin text-brand" />
        ) : (
          <TriangleAlert className="h-5 w-5 text-muted-foreground" />
        )}
        <span className="text-[12px] text-muted-foreground">
          {running ? 'Making video…' : failed ? 'Failed' : 'Image unavailable'}
        </span>
      </div>
    )
  }

  return (
    <>
      <div
        className="group relative shrink-0 grow-0 overflow-hidden rounded-lg border bg-surface-sunken transition-shadow duration-fast hover:shadow-md max-sm:!w-full"
        style={{ width, height: TILE_ROW_HEIGHT, maxWidth: '100%' }}
      >
        <Link href={href} className="block h-full w-full no-underline" aria-label={item.prompt_excerpt}>
          {media}
          <span className="pointer-events-none absolute left-2 top-2 rounded bg-background/85 px-1.5 py-0.5 text-[10px] font-medium backdrop-blur">
            {tileCornerLabel(item)}
          </span>
          <div className="absolute inset-x-0 bottom-0 translate-y-full bg-background/90 p-2.5 backdrop-blur transition-transform duration-fast group-focus-within:translate-y-0 group-hover:translate-y-0 max-md:translate-y-0">
            <p className="line-clamp-2 break-words text-[12px] leading-snug">{item.prompt_excerpt}</p>
            <p className="mt-1 text-[11px] text-muted-foreground">
              {new Date(item.created_at).toLocaleDateString()}
              {' · '}
              <span className={failed ? 'text-destructive' : undefined}>
                {caption ?? item.status}
              </span>
            </p>
          </div>
        </Link>
        <button
          type="button"
          onClick={(e) => { e.preventDefault(); e.stopPropagation(); setDialogOpen(true) }}
          className="absolute right-2 top-2 rounded-md bg-background/85 px-2 py-1 text-[11px] text-destructive opacity-0 backdrop-blur transition-opacity hover:bg-background focus-visible:opacity-100 max-md:opacity-100 group-hover:opacity-100"
        >
          Delete
        </button>
      </div>
      <DeleteGenerationDialog
        open={dialogOpen}
        onOpenChange={setDialogOpen}
        onConfirm={handleConfirmDelete}
        loading={deleting}
        error={deleteError}
      />
    </>
  )
}
