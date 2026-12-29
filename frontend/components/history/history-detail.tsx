'use client'

import { useEffect, useState } from 'react'
import Link from 'next/link'
import { ArrowLeft, Clapperboard, Loader2 } from 'lucide-react'
import { apiRequest, ApiError } from '@/lib/api'
import { PLATFORM_PRESETS } from '@/lib/presets'
import { costLabel, isRunning, startImageLine, startImageLookupFailed, type StartImageLookup } from '@/lib/video'
import type { GenerationDetail } from '@/types'
import type { DeleteGenerationOutcome } from '@/hooks/use-delete-generation'
import { HistoryDownloadButton } from './history-download-button'
import { DeleteGenerationDialog } from './delete-generation-dialog'
import { ErrorMessage } from '@/components/generation/error-message'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Notice } from '@/components/ui/notice'

interface HistoryDetailProps {
  detail: GenerationDetail
  brandId: string
  backSearch?: string
  onDelete: () => Promise<DeleteGenerationOutcome>
  onDeleted: () => void
}

export function HistoryDetail({ detail, brandId, backSearch, onDelete, onDeleted }: HistoryDetailProps) {
  const preset = PLATFORM_PRESETS[detail.platform_preset]
  const backHref = `/${brandId}/history${backSearch ? `?${backSearch}` : ''}`
  const [dialogOpen, setDialogOpen] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState<string | null>(null)
  const [imageUnavailable, setImageUnavailable] = useState(false)
  const isVideo = detail.kind === 'video'
  const running = isRunning(detail.status)
  const showImage = !isVideo && Boolean(detail.image_url) && !imageUnavailable
  const shouldShowUnavailable = !isVideo && detail.status === 'succeeded' && !showImage
  const startImage = useStartImageLookup(brandId, isVideo ? detail.start_image_generation_id : null)

  useEffect(() => {
    setImageUnavailable(false)
  }, [detail.id, detail.image_url])

  async function handleConfirmDelete() {
    setDeleting(true)
    setDeleteError(null)
    const outcome = await onDelete()
    setDeleting(false)
    if (outcome.ok) {
      onDeleted()
    } else {
      setDeleteError(outcome.message ?? 'Failed to delete. Please try again.')
    }
  }

  return (
    <div className="mx-auto flex max-w-3xl flex-col gap-6">
      <Link
        href={backHref}
        className="inline-flex items-center gap-1 text-[13px] text-muted-foreground no-underline hover:text-brand"
      >
        <ArrowLeft className="h-3.5 w-3.5" />
        Back to History
      </Link>

      {showImage && (
        <div className="overflow-hidden rounded-xl border border-[rgba(15,23,42,.10)] shadow-art">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={detail.image_url ?? undefined}
            alt={detail.prompt}
            className="w-full"
            onError={() => setImageUnavailable(true)}
          />
        </div>
      )}

      {isVideo && detail.video_url && (
        <div className="mx-auto overflow-hidden rounded-xl border border-[rgba(15,23,42,.10)] bg-black shadow-art"
          style={{ aspectRatio: `${detail.width} / ${detail.height}`, width: detail.height > detail.width ? 'min(100%, 380px)' : '100%' }}
        >
          <video
            src={detail.video_url}
            poster={detail.poster_url ?? undefined}
            aria-label={detail.prompt}
            className="h-full w-full"
            controls
            playsInline
          />
        </div>
      )}

      {isVideo && running && (
        <Notice variant="info" className="flex items-center gap-2">
          <Loader2 className="h-4 w-4 shrink-0 animate-spin" />
          This video is still being made. Deleting it asks Google to stop it.
        </Notice>
      )}

      {shouldShowUnavailable && (
        <div className="flex min-h-64 items-center justify-center rounded-lg border border-dashed bg-surface-sunken p-6 text-center text-[13px] text-muted-foreground">
          Image unavailable. The saved metadata is still here, but the stored image could not be loaded.
        </div>
      )}

      <div className="flex flex-col gap-4">
        <div>
          <h3 className="text-[13px] font-medium text-muted-foreground">Prompt</h3>
          <p className="mt-1 break-words text-[14px]">{detail.prompt}</p>
        </div>

        <div className="flex flex-wrap gap-2">
          <Badge variant="muted" className="normal-case tracking-normal">{detail.provider}</Badge>
          <Badge variant="muted" className="normal-case tracking-normal">{preset?.label ?? detail.platform_preset}</Badge>
          <Badge
            variant={detail.status === 'failed' ? 'danger' : 'success'}
            className="normal-case tracking-normal"
          >
            {detail.status}
          </Badge>
        </div>

        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          <Meta label="Model" value={detail.model} />
          <Meta label={isVideo ? 'Size' : 'Dimensions'} value={`${detail.width} × ${detail.height}`} mono />
          {isVideo && detail.length_seconds && (
            <Meta label="Length" value={`${detail.length_seconds} s`} />
          )}
          {isVideo && detail.cost_estimate_usd != null && (
            <Meta label="Cost Estimate" value={`${costLabel(detail.cost_estimate_usd)} on your Gemini bill`} />
          )}
          <Meta label="Logo mode" value={detail.logo_mode.replace('_', ' ')} />
          <Meta label="Created" value={new Date(detail.created_at).toLocaleString()} />
          {detail.completed_at && (
            <Meta label="Completed" value={new Date(detail.completed_at).toLocaleString()} />
          )}
        </div>

        {isVideo && (
          <div>
            <h3 className="text-[13px] font-medium text-muted-foreground">Start Image</h3>
            {detail.start_image_generation_id && (startImage === 'exists' || startImage === 'unchecked') ? (
              <Link
                href={`/${brandId}/history/${detail.start_image_generation_id}`}
                className="mt-1 inline-block text-[14px] text-brand underline underline-offset-2"
              >
                The image this video starts from
              </Link>
            ) : !detail.start_image_generation_id || startImage === 'deleted' ? (
              <p className="mt-1 text-[14px]">
                {startImageLine(detail.start_image_generation_id, false)}
              </p>
            ) : (
              <p className="mt-1 text-[14px] text-muted-foreground">…</p>
            )}
          </div>
        )}

        {detail.warnings.length > 0 && (
          <p className="text-[13px] text-muted-foreground">{detail.warnings.join(' ')}</p>
        )}

        {detail.status === 'failed' && detail.error_code && (
          <ErrorMessage
            code={detail.error_code}
            message={detail.error_message ?? detail.error_code}
            brandId={brandId}
            kind={detail.kind}
          />
        )}
      </div>

      <div className="flex items-start gap-3">
        <HistoryDownloadButton
          imageUrl={isVideo ? detail.video_url : detail.image_url}
          downloadFilename={detail.download_filename}
          disabled={imageUnavailable}
          label={isVideo ? 'Download MP4' : 'Download'}
        />
        {!isVideo && detail.status === 'succeeded' && (
          <Button asChild variant="secondary">
            <Link href={`/${brandId}?mode=video&start=${detail.id}`} className="no-underline">
              <Clapperboard className="h-4 w-4" />
              Make a video from this
            </Link>
          </Button>
        )}
        <Button
          type="button"
          variant="outline"
          onClick={() => setDialogOpen(true)}
          className="border-destructive/30 text-destructive hover:bg-destructive/5"
        >
          Delete
        </Button>
      </div>

      <DeleteGenerationDialog
        open={dialogOpen}
        onOpenChange={setDialogOpen}
        onConfirm={handleConfirmDelete}
        loading={deleting}
        error={deleteError}
      />
    </div>
  )
}

/** Looks up a video's Start Image; null while looking, or when the video has none. */
function useStartImageLookup(brandId: string, startImageId: string | null): StartImageLookup | null {
  const [lookup, setLookup] = useState<StartImageLookup | null>(null)
  useEffect(() => {
    setLookup(null)
    if (!startImageId) return
    let cancelled = false
    apiRequest(`/brands/${brandId}/generations/${startImageId}`)
      .then(() => !cancelled && setLookup('exists'))
      .catch((err) => {
        if (!cancelled) setLookup(startImageLookupFailed(err instanceof ApiError ? err.code : 'UNKNOWN'))
      })
    return () => {
      cancelled = true
    }
  }, [brandId, startImageId])
  return lookup
}

function Meta({ label, value, mono }: { label: string; value: string; mono?: boolean }) {
  return (
    <div>
      <h3 className="text-[13px] font-medium text-muted-foreground">{label}</h3>
      <p className={`mt-1 text-[14px] ${mono ? 'font-mono text-[13px]' : ''}`}>{value}</p>
    </div>
  )
}
