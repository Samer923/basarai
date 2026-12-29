'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import Link from 'next/link'
import { Clapperboard, Download, Loader2 } from 'lucide-react'
import { useVideoGeneration } from '@/hooks/use-video-generation'
import type { ActiveKeys } from '@/hooks/use-active-keys'
import { ErrorMessage } from '@/components/generation/error-message'
import { LogoModeSelector } from '@/components/generation/logo-mode-selector'
import { PresetFrame } from '@/components/generation/preset-frame'
import { PromptInput } from '@/components/generation/prompt-input'
import { VideoStage } from '@/components/generation/video-stage'
import { Button } from '@/components/ui/button'
import { Eyebrow } from '@/components/ui/eyebrow'
import { Notice } from '@/components/ui/notice'
import { SegmentedControl } from '@/components/ui/segmented-control'
import { apiRequest } from '@/lib/api'
import { downloadFile } from '@/lib/download'
import { PLATFORM_PRESETS } from '@/lib/presets'
import { cn } from '@/lib/utils'
import {
  DEFAULT_VIDEO_LENGTH,
  VIDEO_LENGTHS,
  VIDEO_PRESET_ROWS,
  costLabel,
  makeVideoLabel,
  videoMetaLine,
  type VideoLength,
} from '@/lib/video'
import {
  EMPTY_STRIP,
  promptExcerpt,
  startImageChoices,
  startImageCropWarning,
  stripHasMore,
  stripWithFailure,
  stripWithPage,
  type StartImageChoice,
  type StartImageStrip,
} from '@/lib/start-images'
import type { GenerationDetail, GenerationHistoryPage, LogoMode, VideoPreset } from '@/types'

const AI_STUDIO_BILLING = 'https://aistudio.google.com/usage'

interface VideoFormProps {
  brandId: string
  brandName: string
  brandHasLogo: boolean
  activeKeys: ActiveKeys
  keysLoading: boolean
  refetchKeys: () => Promise<void>
  initialStartImageId?: string | null
  modeToggle: React.ReactNode
}

/**
 * The Brand's succeeded images, newest first, a page at a time: what a video can start from.
 * A page that fails leaves what is shown in place and the button offers another try.
 */
function useStartImagePages(brandId: string) {
  const [strip, setStrip] = useState<StartImageStrip>(EMPTY_STRIP)
  const [loadingMore, setLoadingMore] = useState(false)
  const request = useRef(0)

  const fetchPage = useCallback(
    (cursor: string | null) => {
      const params = new URLSearchParams({ kind: 'image', status: 'succeeded' })
      if (cursor) params.set('cursor', cursor)
      return apiRequest<GenerationHistoryPage>(`/brands/${brandId}/generations?${params}`)
    },
    [brandId],
  )

  const load = useCallback(
    async (cursor: string | null) => {
      const id = request.current
      try {
        const page = await fetchPage(cursor)
        if (request.current !== id) return
        setStrip((prev) => stripWithPage(prev, page))
      } catch {
        if (request.current !== id) return
        setStrip(stripWithFailure)
      }
    },
    [fetchPage],
  )

  useEffect(() => {
    request.current += 1
    setStrip(EMPTY_STRIP)
    void load(null)
  }, [load])

  async function loadMore() {
    if (loadingMore) return
    setLoadingMore(true)
    try {
      await load(strip.cursor)
    } finally {
      setLoadingMore(false)
    }
  }

  return { loaded: strip.images, hasMore: stripHasMore(strip), failed: strip.failed, loadingMore, loadMore }
}

/** The image a "Make a video from this" link chose, fetched on its own so an older one shows. */
function usePreselectedStartImage(brandId: string, preselectedId: string | null) {
  const [preselected, setPreselected] = useState<StartImageChoice | null>(null)

  useEffect(() => {
    setPreselected(null)
    if (!preselectedId) return
    let cancelled = false
    apiRequest<GenerationDetail>(`/brands/${brandId}/generations/${preselectedId}`)
      .then((detail) => {
        if (!cancelled) setPreselected({ ...detail, prompt_excerpt: promptExcerpt(detail.prompt) })
      })
      .catch(() => {
        // The strip still shows the loaded pages; the User can pick another image there.
      })
    return () => {
      cancelled = true
    }
  }, [brandId, preselectedId])

  return preselected
}

function VideoAccessNotice({
  access,
  brandId,
  onCheckAgain,
  checking,
}: {
  access: ActiveKeys['video']
  brandId: string
  onCheckAgain: () => void
  checking: boolean
}) {
  if (access === 'no_key') {
    return (
      <Notice variant="warning">
        Videos need a Gemini key on a paid plan.{' '}
        <Link href={`/${brandId}/keys`} className="font-medium underline underline-offset-2">
          Add one in this Brand&apos;s settings
        </Link>
        .
      </Notice>
    )
  }
  if (access === 'no_access') {
    return (
      <Notice variant="warning" className="flex flex-wrap items-center gap-x-2 gap-y-1.5">
        <span>
          This Brand&apos;s Gemini key can&apos;t make videos. Turn on billing for its project in{' '}
          <a href={AI_STUDIO_BILLING} target="_blank" rel="noreferrer" className="font-medium underline underline-offset-2">
            AI Studio
          </a>
          .
        </span>
        <Button type="button" size="sm" variant="secondary" onClick={onCheckAgain} disabled={checking}>
          {checking ? 'Checking…' : 'Check again'}
        </Button>
      </Notice>
    )
  }
  return null
}

export function VideoForm({
  brandId,
  brandName,
  brandHasLogo,
  activeKeys,
  keysLoading,
  refetchKeys,
  initialStartImageId,
  modeToggle,
}: VideoFormProps) {
  const [prompt, setPrompt] = useState('')
  const [preset, setPreset] = useState<VideoPreset>('instagram_reel')
  const [length, setLength] = useState<VideoLength>(DEFAULT_VIDEO_LENGTH)
  const [logoMode, setLogoMode] = useState<LogoMode>('none')
  const [startImageId, setStartImageId] = useState<string | null>(initialStartImageId ?? null)
  const [checking, setChecking] = useState(false)
  const [downloading, setDownloading] = useState(false)
  const [downloadError, setDownloadError] = useState<string | null>(null)

  const { state, start, reset } = useVideoGeneration(brandId)
  const { loaded, hasMore, failed: pageFailed, loadingMore, loadMore } = useStartImagePages(brandId)
  const preselectedImage = usePreselectedStartImage(brandId, initialStartImageId ?? null)
  const startImages = startImageChoices(loaded, preselectedImage)

  const presetInfo = PLATFORM_PRESETS[preset]
  const startImage = startImages.find((image) => image.id === startImageId) ?? null
  const cropWarning = startImage ? startImageCropWarning(startImage, presetInfo) : null
  const trimmedLen = prompt.trim().length
  const busy = state.status === 'starting' || state.status === 'running'
  const access = keysLoading ? 'ok' : activeKeys.video
  const disabled = busy || keysLoading || access !== 'ok'
  const submitDisabled = disabled || trimmedLen < 3 || trimmedLen > 4000

  const video = state.status === 'done' || state.status === 'running' ? state.video : null
  const finished = state.status === 'done' && state.video.status === 'succeeded' ? state.video : null
  const failed = state.status === 'done' && state.video.status === 'failed' ? state.video : null

  function changePreset(next: VideoPreset) {
    if (state.status === 'done') reset()
    setPreset(next)
  }

  async function checkAgain() {
    setChecking(true)
    try {
      await apiRequest(`/brands/${brandId}/video-access/check-again`, { method: 'POST' })
      await refetchKeys()
    } finally {
      setChecking(false)
    }
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    if (submitDisabled) return
    setDownloadError(null)
    await start({
      prompt: prompt.trim(),
      platform_preset: preset,
      length_seconds: length,
      logo_mode: logoMode,
      start_image_generation_id: startImageId,
    })
  }

  async function handleDownload() {
    if (!finished?.video_url || !finished.download_filename) return
    setDownloading(true)
    setDownloadError(null)
    try {
      await downloadFile(finished.video_url, finished.download_filename)
    } catch (err) {
      setDownloadError(err instanceof Error ? err.message : 'Download failed. Please try again.')
    } finally {
      setDownloading(false)
    }
  }

  const stageStatus = finished ? 'done' : busy ? 'running' : 'empty'
  const shownPreset = video ? PLATFORM_PRESETS[video.platform_preset] : presetInfo
  const shownLength = video?.length_seconds ?? length

  return (
    <div className="grid gap-[22px] xl:grid-cols-[minmax(360px,430px)_1fr] xl:items-start">
      <form onSubmit={handleSubmit} className="flex flex-col gap-[13px] xl:max-h-[calc(100dvh-3rem)]">
        <div className="shrink-0 space-y-3">
          <div>
            <h1 className="text-[30px] font-semibold leading-[1.16] tracking-tight">Generate</h1>
            <p className="mt-1 text-[14px] text-muted-foreground">
              Describe the video. Google makes it with sound, in {brandName}&apos;s voice.
            </p>
          </div>
          {modeToggle}
          <VideoAccessNotice access={access} brandId={brandId} onCheckAgain={checkAgain} checking={checking} />
        </div>
        <div className="shrink-0">
          <PromptInput
            value={prompt}
            onChange={setPrompt}
            disabled={disabled}
            placeholder="Describe the scene, the motion and the sound…"
          />
        </div>
        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto pr-1">
          {VIDEO_PRESET_ROWS.map((row) => (
            <div key={row.label} className="flex flex-col gap-2">
              <Eyebrow>{row.label}</Eyebrow>
              <div role="radiogroup" aria-label={row.label} className="flex flex-wrap gap-2">
                {row.presets.map((id) => (
                  <PresetFrame
                    key={id}
                    preset={{ ...PLATFORM_PRESETS[id], shortLabel: PLATFORM_PRESETS[id].label }}
                    selected={preset === id}
                    disabled={disabled}
                    onSelect={() => changePreset(id)}
                  />
                ))}
              </div>
            </div>
          ))}

          <div className="flex flex-col gap-2">
            <Eyebrow>Start from an image (optional)</Eyebrow>
            <div role="radiogroup" aria-label="Start image" className="flex gap-2 overflow-x-auto pb-1">
              <button
                type="button"
                role="radio"
                aria-checked={startImageId === null}
                disabled={disabled}
                onClick={() => setStartImageId(null)}
                className={cn(
                  'flex h-[72px] w-[72px] shrink-0 items-center justify-center rounded-md border bg-card text-[12px] font-medium',
                  startImageId === null ? 'border-brand shadow-[0_0_0_3px_var(--brand-ring)]' : 'border-border',
                )}
              >
                None
              </button>
              {startImages.map((image) => (
                <button
                  key={image.id}
                  type="button"
                  role="radio"
                  aria-checked={startImageId === image.id}
                  aria-label={image.prompt_excerpt}
                  title={image.prompt_excerpt}
                  disabled={disabled}
                  onClick={() => setStartImageId(image.id)}
                  className={cn(
                    'h-[72px] w-[72px] shrink-0 overflow-hidden rounded-md border bg-card',
                    startImageId === image.id ? 'border-brand shadow-[0_0_0_3px_var(--brand-ring)]' : 'border-border',
                  )}
                >
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img src={image.image_url ?? ''} alt="" className="h-full w-full object-cover" />
                </button>
              ))}
              {hasMore && (
                <button
                  type="button"
                  disabled={disabled || loadingMore}
                  onClick={loadMore}
                  className="flex h-[72px] w-[72px] shrink-0 items-center justify-center rounded-md border border-dashed border-border bg-card text-[12px] font-medium text-muted-foreground hover:text-foreground"
                >
                  {loadingMore ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : pageFailed ? (
                    'Try again'
                  ) : (
                    'Older images'
                  )}
                </button>
              )}
            </div>
            {cropWarning && <p className="text-[12px] text-muted-foreground">{cropWarning}</p>}
          </div>
        </div>
        <div className="shrink-0 space-y-3 border-t border-border-subtle pt-3">
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="flex flex-col gap-2">
              <Eyebrow>Length</Eyebrow>
              <SegmentedControl
                aria-label="Length"
                value={String(length)}
                onChange={(value) => setLength(Number(value) as VideoLength)}
                disabled={disabled}
                options={VIDEO_LENGTHS.map((l) => ({
                  value: String(l.seconds),
                  label: `${l.seconds} s · ${costLabel(l.costEstimateUsd)}`,
                }))}
              />
            </div>
            <LogoModeSelector
              value={logoMode}
              onChange={setLogoMode}
              brandHasLogo={brandHasLogo}
              brandId={brandId}
              disabled={disabled}
            />
          </div>
          <Button type="submit" size="lg" className="w-full" disabled={submitDisabled}>
            {busy ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
                Making video…
              </>
            ) : (
              <>
                <Clapperboard className="h-4 w-4" />
                {makeVideoLabel(length)}
              </>
            )}
          </Button>
          {state.status === 'error' && (
            <ErrorMessage code={state.code} message={state.message} brandId={brandId} kind="video" />
          )}
          {failed && (
            <ErrorMessage
              code={failed.error_code ?? 'UNKNOWN'}
              message={failed.error_message ?? 'This video failed. Try again.'}
              brandId={brandId}
              kind="video"
            />
          )}
          {video && video.warnings.length > 0 && (
            <p className="text-[12px] text-muted-foreground">{video.warnings.join(' ')}</p>
          )}
        </div>
      </form>

      <div className="flex min-w-0 flex-col gap-3">
        <VideoStage
          status={stageStatus}
          preset={shownPreset}
          lengthSeconds={shownLength}
          startedAt={state.status === 'running' ? state.startedAt : undefined}
          videoUrl={finished?.video_url}
          posterUrl={finished?.poster_url}
          label={finished?.prompt}
        />
        <div className="flex items-center justify-between gap-3">
          <p className="font-mono text-[12px] text-muted-foreground">
            {finished
              ? videoMetaLine(finished)
              : `${shownPreset.width} × ${shownPreset.height} · ${shownLength} s · Gemini`}
          </p>
          <Button
            type="button"
            variant={finished ? 'default' : 'secondary'}
            onClick={handleDownload}
            disabled={!finished?.video_url || downloading}
          >
            <Download className="h-4 w-4" />
            {downloading ? 'Downloading…' : 'Download MP4'}
          </Button>
        </div>
        {downloadError && <p className="text-[12px] text-destructive">{downloadError}</p>}
      </div>
    </div>
  )
}
