import { PLATFORM_PRESETS } from './presets'
import { costLabel, isRunning } from './video'
import type {
  GenerationHistoryItem,
  GenerationKind,
  GenerationKindCounts,
} from '../types'

/** The History gallery's row height in px: every tile is this high, in its own shape. */
export const TILE_ROW_HEIGHT = 240

export function tileWidth(size: { width: number; height: number }, rowHeight: number): number {
  return Math.round((rowHeight * size.width) / size.height)
}

/**
 * A tile's box: one row high in its own shape. On a small screen the tile goes full width
 * and drops the fixed height, so the aspect ratio sets its height and the shape survives.
 */
export function tileStyle(size: { width: number; height: number }, rowHeight: number) {
  return {
    width: tileWidth(size, rowHeight),
    height: rowHeight,
    maxWidth: '100%',
    aspectRatio: `${size.width} / ${size.height}`,
  }
}

type Tile = Pick<
  GenerationHistoryItem,
  'kind' | 'platform_preset' | 'status' | 'length_seconds' | 'cost_estimate_usd'
>

export function tileCornerLabel(item: Pick<Tile, 'kind' | 'platform_preset'>): string {
  const kind = item.kind === 'video' ? 'Video' : 'Image'
  return `${kind} · ${PLATFORM_PRESETS[item.platform_preset]?.label ?? item.platform_preset}`
}

/** The tile's status line: running and failed say so; a finished video adds length and cost. */
export function tileCaption(item: Tile): string | null {
  if (item.status === 'failed') return 'Failed'
  if (isRunning(item.status)) return 'Making video… usually under a minute'
  if (item.kind !== 'video') return null
  const parts: string[] = []
  if (item.length_seconds) parts.push(`${item.length_seconds} s`)
  if (item.cost_estimate_usd != null) parts.push(costLabel(item.cost_estimate_usd))
  return parts.join(' · ') || null
}

export type KindTab = { value: 'everything' | GenerationKind; label: string }

export const KIND_TABS: KindTab[] = [
  { value: 'everything', label: 'Everything' },
  { value: 'image', label: 'Images' },
  { value: 'video', label: 'Videos' },
]

export function kindTabLabel(tab: KindTab, counts: GenerationKindCounts | null): string {
  return counts ? `${tab.label} ${counts[tab.value]}` : tab.label
}
