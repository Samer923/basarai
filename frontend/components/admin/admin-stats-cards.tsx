import { AdminStats } from '@/types'
import { costLabel } from '@/lib/video'

interface AdminStatsCardsProps {
  stats: AdminStats
}

function StatCard({ label, value, hint }: { label: string; value: number | string; hint?: string }) {
  return (
    <div className="rounded-lg border border-border px-4 py-[15px]">
      <p className="text-[12px] text-[#475569]">{label}</p>
      <p className="mt-1 text-[25px] font-semibold tabular-nums">{value}</p>
      {hint && <p className="mt-0.5 text-[11px] text-muted-foreground">{hint}</p>}
    </div>
  )
}

function seconds(value: number | null): string {
  return value == null ? '—' : `${Math.round(value)} s`
}

export function AdminStatsCards({ stats }: AdminStatsCardsProps) {
  return (
    <div className="grid gap-3">
      <div className="grid gap-3 sm:grid-cols-3 lg:grid-cols-5">
        <StatCard label="Accounts" value={stats.total_accounts} />
        <StatCard label="Brands" value={stats.total_brands} />
        <StatCard label="Generations" value={stats.total_generations} />
        <StatCard label="Images" value={stats.generations_by_kind.image} />
        <StatCard label="Videos" value={stats.generations_by_kind.video} />
      </div>

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard label="Pending" value={stats.generations_by_status.pending} />
        <StatCard label="Processing" value={stats.generations_by_status.processing} />
        <StatCard label="Succeeded" value={stats.generations_by_status.succeeded} />
        <StatCard label="Failed" value={stats.generations_by_status.failed} />
      </div>

      <div className="grid gap-3 sm:grid-cols-2">
        <StatCard label="OpenAI generations" value={stats.generations_by_provider.openai} />
        <StatCard label="Gemini generations" value={stats.generations_by_provider.gemini} />
      </div>

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard label="Last 7 days" value={stats.generations_last_7d} />
        <StatCard label="Last 30 days" value={stats.generations_last_30d} />
        <StatCard label="Completed brand kits" value={stats.brand_kits_complete} />
        <StatCard label="Active provider keys" value={stats.active_provider_keys} />
      </div>

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard
          label="Video spend, last 30 days"
          value={costLabel(stats.video_spend_last_30d_usd)}
          hint="An estimate, on Users' own Gemini bills"
        />
        <StatCard label="Video time, median" value={seconds(stats.video_seconds_p50)} hint="Sent to finished, 30 days" />
        <StatCard label="Video time, 90th percentile" value={seconds(stats.video_seconds_p90)} hint="Sent to finished, 30 days" />
        <StatCard label="Gemini keys without video access" value={stats.gemini_keys_without_video_access} />
      </div>

      <div className="overflow-hidden rounded-lg border border-border">
        <h2 className="border-b border-border px-4 py-3 text-[13px] font-semibold">Failures, last 30 days</h2>
        {stats.failures_last_30d.length === 0 ? (
          <p className="px-4 py-3 text-[13px] text-muted-foreground">No failures.</p>
        ) : (
          <table className="w-full text-[13px]">
            <thead className="bg-surface-sunken text-left text-micro font-semibold uppercase tracking-[0.09em] text-muted-foreground">
              <tr>
                <th className="px-4 py-2">Error code</th>
                <th className="px-4 py-2 text-right">Images</th>
                <th className="px-4 py-2 text-right">Videos</th>
              </tr>
            </thead>
            <tbody>
              {stats.failures_last_30d.map((failure) => (
                <tr key={failure.error_code} className="border-t border-border-subtle">
                  <td className="px-4 py-2 font-mono text-[12px]">{failure.error_code}</td>
                  <td className="px-4 py-2 text-right tabular-nums">{failure.image}</td>
                  <td className="px-4 py-2 text-right tabular-nums">{failure.video}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  )
}
