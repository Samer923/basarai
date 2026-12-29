'use client'

import { use, useCallback, useMemo } from 'react'
import { useRouter, useSearchParams } from 'next/navigation'
import { useGenerationHistory } from '@/hooks/use-generation-history'
import { useDeleteGeneration } from '@/hooks/use-delete-generation'
import { useBrand } from '@/hooks/use-brand'
import { HistoryList } from '@/components/history/history-list'
import { HistoryFilters } from '@/components/history/history-filters'
import { SegmentedControl } from '@/components/ui/segmented-control'
import { KIND_TABS, kindTabLabel } from '@/lib/history'

interface HistoryPageProps {
  params: Promise<{ brandId: string }>
}

function buildHistorySearch(
  provider?: string, status?: string, preset?: string, cursor?: string | null, kind?: string,
) {
  const params = new URLSearchParams()
  if (kind) params.set('kind', kind)
  if (provider) params.set('provider', provider)
  if (status) params.set('status', status)
  if (preset) params.set('preset', preset)
  if (cursor) params.set('cursor', cursor)
  return params.toString()
}

export default function HistoryPage({ params }: HistoryPageProps) {
  const { brandId } = use(params)
  const router = useRouter()
  const searchParams = useSearchParams()
  const { brand } = useBrand(brandId)

  const provider = searchParams.get('provider') ?? undefined
  const status = searchParams.get('status') ?? undefined
  const preset = searchParams.get('preset') ?? undefined
  const cursor = searchParams.get('cursor') ?? undefined
  const kindParam = searchParams.get('kind')
  const kind = kindParam === 'image' || kindParam === 'video' ? kindParam : undefined

  const { items, counts, loading, loadingMore, error, hasNext, activeCursor, loadMore, removeItem } =
    useGenerationHistory(brandId, provider, status, cursor, kind)
  const { deleteGeneration } = useDeleteGeneration(brandId)

  function updateFilters(
    newProvider?: string, newStatus?: string, newPreset?: string, newKind: string | undefined = kind,
  ) {
    const qs = buildHistorySearch(newProvider, newStatus, newPreset, null, newKind)
    router.push(`/${brandId}/history${qs ? `?${qs}` : ''}`)
  }

  const handleLoadMore = useCallback(async () => {
    const loadedCursor = await loadMore()
    if (!loadedCursor) return
    const qs = buildHistorySearch(provider, status, preset, loadedCursor, kind)
    window.history.replaceState(null, '', `/${brandId}/history${qs ? `?${qs}` : ''}`)
  }, [brandId, loadMore, provider, status, preset, kind])

  const handleDelete = useCallback(
    async (generationId: string) => {
      const outcome = await deleteGeneration(generationId)
      if (outcome.ok) removeItem(generationId)
      return outcome
    },
    [deleteGeneration, removeItem],
  )

  const visibleItems = useMemo(
    () => (preset ? items.filter((item) => item.platform_preset === preset) : items),
    [items, preset],
  )

  const filterString = buildHistorySearch(provider, status, preset, activeCursor, kind) || undefined

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-[30px] font-semibold leading-[1.16] tracking-tight">History</h1>
          <p className="mt-1 text-[14px] text-muted-foreground">
            {brand?.name ?? 'Brand'} · {visibleItems.length}
            {hasNext ? '+' : ''} {preset ? 'matching' : 'generations'}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
        <SegmentedControl
          aria-label="Kind"
          value={kind ?? 'everything'}
          onChange={(v) => updateFilters(provider, status, preset, v === 'everything' ? undefined : v)}
          options={KIND_TABS.map((tab) => ({ value: tab.value, label: kindTabLabel(tab, counts) }))}
        />
        <HistoryFilters
          provider={provider}
          status={status}
          preset={preset}
          onProviderChange={(v) => updateFilters(v, status, preset)}
          onStatusChange={(v) => updateFilters(provider, v, preset)}
          onPresetChange={(v) => updateFilters(provider, status, v)}
        />
        </div>
      </div>
      <HistoryList
        items={visibleItems}
        loading={loading}
        loadingMore={loadingMore}
        error={error}
        hasNext={hasNext}
        onLoadMore={handleLoadMore}
        brandId={brandId}
        search={filterString}
        filtered={Boolean(provider || status || preset || kind)}
        onDelete={handleDelete}
      />
    </div>
  )
}
