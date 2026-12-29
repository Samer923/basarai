'use client'

import { useEffect, useState } from 'react'
import { Clapperboard, Loader2 } from 'lucide-react'
import { cn } from '@/lib/utils'
import { aspectRatioLabel, type PresetInfo } from '@/lib/presets'
import { elapsedLabel } from '@/lib/video'

export type VideoStageStatus = 'empty' | 'running' | 'done'

interface VideoStageProps {
  status: VideoStageStatus
  preset: PresetInfo
  lengthSeconds: number
  startedAt?: number
  videoUrl?: string | null
  posterUrl?: string | null
  label?: string
}

function Elapsed({ since }: { since: number }) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const tick = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(tick)
  }, [])
  return <span className="font-mono tabular-nums">{elapsedLabel(Math.max(0, now - since))}</span>
}

export function VideoStage({
  status,
  preset,
  lengthSeconds,
  startedAt,
  videoUrl,
  posterUrl,
  label,
}: VideoStageProps) {
  const landscape = preset.width >= preset.height

  return (
    <div
      className="flex min-h-[460px] w-full items-center justify-center rounded-xl p-6"
      style={{
        background:
          'radial-gradient(120% 90% at 50% 0%, color-mix(in srgb, var(--brand) 5%, transparent), transparent 60%), hsl(var(--surface-sunken))',
      }}
    >
      <div
        className={cn(
          'relative overflow-hidden rounded-lg transition-[width,height,aspect-ratio,box-shadow,border-color] duration-slow ease-out',
          status === 'empty' && 'border-[1.5px] border-dashed border-[#CBD5E1]',
          status === 'running' && 'border border-border bg-card shadow-md',
          status === 'done' && 'border border-[rgba(15,23,42,.10)] bg-black shadow-art',
        )}
        style={{
          aspectRatio: `${preset.width} / ${preset.height}`,
          width: landscape
            ? 'min(100%, 640px)'
            : `min(100%, ${Math.round(560 * (preset.width / preset.height))}px)`,
        }}
      >
        {status === 'empty' && (
          <div className="flex h-full flex-col items-center justify-center gap-3 px-6 text-center">
            <span className="inline-flex h-[52px] w-[52px] items-center justify-center rounded-full bg-brand-weak text-brand">
              <Clapperboard className="h-5 w-5" />
            </span>
            <p className="max-w-[24ch] font-display text-[22px] leading-tight text-[#475569]">
              A {lengthSeconds}-second video with sound.
            </p>
            <p className="font-mono text-[12px] text-muted-foreground">
              {preset.label} · {aspectRatioLabel(preset.width, preset.height)} · {preset.width}×{preset.height} · {lengthSeconds} s
            </p>
          </div>
        )}

        {status === 'running' && (
          <div
            role="status"
            className="flex h-full flex-col items-center justify-center gap-3 px-6 text-center"
          >
            <Loader2 className="h-6 w-6 animate-spin text-brand" />
            <p className="text-[15px] font-medium">
              Making your video… {startedAt && <Elapsed since={startedAt} />}
            </p>
            <p className="max-w-[30ch] text-[13px] text-muted-foreground">
              Usually under a minute. You can leave this page; it will be in History.
            </p>
          </div>
        )}

        {status === 'done' && videoUrl && (
          <video
            key={videoUrl}
            src={videoUrl}
            poster={posterUrl ?? undefined}
            aria-label={label ?? 'Generated video'}
            className="h-full w-full animate-basar-reveal object-cover"
            autoPlay
            muted
            loop
            playsInline
            controls
          />
        )}
      </div>
    </div>
  )
}
