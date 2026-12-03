import { useEffect, useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlertTriangle, ChevronLeft, ChevronRight, Download, Loader2, Pencil, Play, Plus, Power, Share2,
} from 'lucide-react'
import { openStockPreview } from './host/bridge'
import { boardTag, fmtBigNum, fmtPrice, priceColorClass } from './host/format'
import { PageHeader } from './host/PageHeader'
import {
  surgeApi, surgeKeys,
  type PerfStatus, type PickItem, type PicksResult, type ScanStatus, type Stat, type Strategy,
} from './client'
import { StrategyEditor, emptyStrategy } from './StrategyEditor'

const btnCls =
  'inline-flex h-7 items-center gap-1 rounded border border-border bg-base px-2 text-[11px] text-secondary transition-colors hover:text-foreground disabled:opacity-50'
const selectCls =
  'h-7 rounded border border-border bg-base px-2 text-[11px] text-foreground outline-none'

/** 小数制涨跌 (0.05 = +5%); 空值显示 '-' */
export function fmtRet(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return '-'
  const sign = v > 0 ? '+' : ''
  return `${sign}${(v * 100).toFixed(2)}%`
}

/** 接口百分数字段 (0.35 = 0.35%); 竞价换手常见 0.0013% 这种小值, 小于 0.1 时保留 4 位 */
export function fmtRawPct(v: unknown): string {
  if (typeof v !== 'number' || !Number.isFinite(v)) return '-'
  return `${v.toFixed(Math.abs(v) < 0.1 && v !== 0 ? 4 : 2)}%`
}

function num(v: unknown): number | null {
  return typeof v === 'number' && Number.isFinite(v) ? v : null
}

const STATUS_TEXT: Record<PerfStatus, string> = {
  frozen: '已收盘',
  live: '盘中实时',
  kline: '日K收盘',
  pending: '未到',
  missing: '无数据',
  error: '行情失败',
  empty: '',
}

type SortKey = 'rank' | 'auction_pct' | 'auction_amount' | 'auction_yesterday_ratio_pct'
  | 'auction_volume_ratio' | 'auction_turnover_pct' | 'auction_unmatched' | 'float_market_cap'
  | 't0' | 't1' | 'total'

const COLUMNS: { key: SortKey; label: string; render: (r: PickItem) => React.ReactNode; className?: (r: PickItem) => string }[] = [
  { key: 'auction_pct', label: '竞价涨幅', render: r => fmtRawPct(r.auction_pct), className: r => priceColorClass(num(r.auction_pct)) },
  { key: 'auction_amount', label: '竞价额', render: r => fmtBigNum(num(r.auction_amount)) },
  { key: 'auction_yesterday_ratio_pct', label: '昨比', render: r => fmtRawPct(r.auction_yesterday_ratio_pct) },
  { key: 'auction_volume_ratio', label: '量比', render: r => { const v = num(r.auction_volume_ratio); return v == null ? '-' : v.toFixed(2) } },
  { key: 'auction_turnover_pct', label: '换手', render: r => fmtRawPct(r.auction_turnover_pct) },
  { key: 'auction_unmatched', label: '未匹配', render: r => fmtBigNum(num(r.auction_unmatched)) },
  { key: 'float_market_cap', label: '流通市值', render: r => fmtBigNum(num(r.float_market_cap)) },
  { key: 't0', label: 'T+0', render: r => fmtRet(r.t0), className: r => `font-medium ${priceColorClass(r.t0)}` },
  { key: 't1', label: 'T+1', render: r => fmtRet(r.t1), className: r => `font-medium ${priceColorClass(r.t1)}` },
  { key: 'total', label: '总盈亏', render: r => fmtRet(r.total), className: r => `font-semibold ${priceColorClass(r.total)}` },
]

function StatCard({ title, stat, hint }: { title: string; stat?: Stat; hint?: string }) {
  return (
    <div className="min-w-[120px] flex-1 rounded-card border border-border bg-surface/80 px-3 py-2">
      <div className="flex items-center justify-between text-[10px] text-muted">
        <span>{title}</span>
        {hint && <span>{hint}</span>}
      </div>
      <div className={`mt-0.5 text-base font-semibold tabular-nums ${priceColorClass(stat?.avg ?? null)}`}>
        {fmtRet(stat?.avg)}
      </div>
      <div className="text-[10px] text-muted">
        胜率 {stat?.win_rate == null ? '-' : `${(stat.win_rate * 100).toFixed(0)}%`} · 样本 {stat?.n ?? 0}
      </div>
    </div>
  )
}

function inAuctionWindow(): boolean {
  const parts = new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Asia/Shanghai', hour: '2-digit', minute: '2-digit', hour12: false,
  }).format(new Date())
  return parts >= '09:24' && parts <= '09:31'
}

export function AuctionSurgePage() {
  const qc = useQueryClient()
  const [date, setDate] = useState('')
  const [sortKey, setSortKey] = useState<SortKey>('rank')
  const [sortDesc, setSortDesc] = useState(false)
  const [editing, setEditing] = useState<Strategy | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)

  const metaQ = useQuery({ queryKey: surgeKeys.meta(), queryFn: surgeApi.meta, staleTime: 30_000 })
  const strategiesQ = useQuery({ queryKey: surgeKeys.strategies(), queryFn: surgeApi.strategies, staleTime: 30_000 })
  const currentId = strategiesQ.data?.current ?? metaQ.data?.settings.strategy_id ?? ''
  const strategies = strategiesQ.data?.items ?? []
  const autoEnabled = metaQ.data?.settings.auto_enabled ?? false

  const statusQ = useQuery({
    queryKey: surgeKeys.status(),
    queryFn: surgeApi.scanStatus,
    refetchInterval: q => (q.state.data?.busy ? 1_000 : autoEnabled && inAuctionWindow() ? 3_000 : false),
  })
  const status: ScanStatus | undefined = statusQ.data

  const picksQ = useQuery({
    queryKey: surgeKeys.picks(date, currentId),
    queryFn: () => surgeApi.picks(date, currentId),
    enabled: Boolean(currentId),
    refetchInterval: q => {
      const p = q.state.data?.perf
      return p?.t0_status === 'live' || p?.t1_status === 'live' ? 15_000 : false
    },
  })
  const picks: PicksResult | undefined = picksQ.data

  // 扫描结束后刷新名单
  const finishedAt = status?.finished_at ?? status?.picked_at
  useEffect(() => {
    if (finishedAt) void qc.invalidateQueries({ queryKey: ['custom', 'auction-surge', 'picks'] })
  }, [finishedAt, qc])

  const settingsM = useMutation({
    mutationFn: (patch: Parameters<typeof surgeApi.saveSettings>[0]) => surgeApi.saveSettings(patch),
    onSuccess: () => { setActionError(null); void qc.invalidateQueries({ queryKey: surgeKeys.all }) },
    onError: (e: Error) => setActionError(e.message),
  })
  const scanM = useMutation({
    mutationFn: (force: boolean) => surgeApi.scan(force),
    onSuccess: () => { setActionError(null); setDate(''); void qc.invalidateQueries({ queryKey: surgeKeys.status() }) },
    onError: (e: Error) => setActionError(e.message),
  })
  const csvM = useMutation({
    mutationFn: () => surgeApi.exportCsv({ strategyId: currentId }),
    onError: (e: Error) => setActionError(e.message),
  })
  const shareM = useMutation({
    mutationFn: () => surgeApi.sharePackage(),
    onError: (e: Error) => setActionError(e.message),
  })

  const dates = picks?.dates ?? []
  const activeDate = picks?.date ?? ''
  const idx = dates.findIndex(d => d.date === activeDate)
  const busy = Boolean(status?.busy) || scanM.isPending

  const items = useMemo(() => {
    const list = [...(picks?.items ?? [])]
    if (sortKey === 'rank') return sortDesc ? list.reverse() : list
    const val = (r: PickItem) => num(r[sortKey])
    return list.sort((a, b) => {
      const x = val(a), y = val(b)
      if (x == null && y == null) return a.rank - b.rank
      if (x == null) return 1
      if (y == null) return -1
      return sortDesc ? y - x : x - y
    })
  }, [picks?.items, sortKey, sortDesc])
  const navList = useMemo(() => items.map(r => ({ symbol: r.thscode, name: r.name })), [items])

  const onSort = (k: SortKey) => {
    if (k === sortKey) setSortDesc(d => !d)
    else { setSortKey(k); setSortDesc(k !== 'rank') }
  }

  const onScan = () => {
    const today = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(new Date())
    const exists = dates.some(d => d.date === today && d.has_picks)
    if (exists && !window.confirm('今天已经出票。重新扫描会覆盖今天的出票记录和快照，继续？')) return
    scanM.mutate(exists)
  }

  const perf = picks?.perf ?? {}
  const t0Hint = perf.t0_status ? STATUS_TEXT[perf.t0_status] : ''
  const t1Hint = perf.t1_status ? STATUS_TEXT[perf.t1_status] : ''
  const fuyao = metaQ.data?.fuyao
  const timings = picks?.snapshot_meta?.timings

  return (
    <div className="flex h-full flex-col">
      <PageHeader
        title="竞价异动"
        subtitle="9:25 集合竞价终态快照 · 按当前策略出票 · T+0 / T+1 实时涨跌，15:05 收盘冻结"
        right={
          <div className="flex flex-wrap items-center justify-end gap-1.5">
            <button type="button" className={btnCls} disabled={csvM.isPending} onClick={() => csvM.mutate()}
              title="按当前策略导出全部日期的出票与涨跌">
              {csvM.isPending ? <Loader2 className="h-3 w-3 animate-spin" /> : <Download className="h-3 w-3" />}
              导出 CSV
            </button>
            <button type="button" className={btnCls} disabled={shareM.isPending} onClick={() => shareM.mutate()}
              title="导出为扩展包（含全部策略），对方在 设置 → 导入与备份 安装">
              {shareM.isPending ? <Loader2 className="h-3 w-3 animate-spin" /> : <Share2 className="h-3 w-3" />}
              分享扩展包
            </button>
          </div>
        }
      />

      <div className="flex-1 space-y-3 overflow-y-auto px-5 py-3">
        {fuyao && !fuyao.available && (
          <div role="alert" className="flex items-center gap-2 rounded border border-warning/30 bg-warning/10 px-3 py-2 text-[11px] text-warning">
            <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
            fuyao 数据源未就绪：{fuyao.message}。请在 设置 → 数据源 配置 API Key。
          </div>
        )}

        {/* 控制栏 */}
        <div className="flex flex-wrap items-center gap-2 rounded-card border border-border bg-surface/80 px-3 py-2">
          <div className="flex items-center gap-1">
            <button type="button" aria-label="前一天" className={btnCls}
              disabled={idx < 0 || idx >= dates.length - 1} onClick={() => setDate(dates[idx + 1].date)}>
              <ChevronLeft className="h-3 w-3" />
            </button>
            <select aria-label="选择日期" className={selectCls} value={activeDate}
              onChange={e => setDate(e.target.value)} disabled={dates.length === 0}>
              {dates.length === 0 && <option value="">暂无数据</option>}
              {dates.map(d => (
                <option key={d.date} value={d.date}>{d.date}{d.has_picks ? '' : '（仅快照）'}</option>
              ))}
            </select>
            <button type="button" aria-label="后一天" className={btnCls}
              disabled={idx <= 0} onClick={() => setDate(dates[idx - 1].date)}>
              <ChevronRight className="h-3 w-3" />
            </button>
          </div>

          <div className="flex items-center gap-1">
            <span className="text-[11px] text-muted">出票策略</span>
            <select aria-label="出票策略" className={selectCls} value={currentId}
              disabled={settingsM.isPending}
              onChange={e => settingsM.mutate({ strategy_id: e.target.value })}>
              {strategies.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}
            </select>
            <button type="button" aria-label="编辑策略" className={btnCls}
              disabled={!metaQ.data || !strategies.find(s => s.id === currentId)}
              onClick={() => setEditing(strategies.find(s => s.id === currentId) ?? null)}>
              <Pencil className="h-3 w-3" />
            </button>
            <button type="button" aria-label="新建策略" className={btnCls} disabled={!metaQ.data}
              onClick={() => setEditing(emptyStrategy())}>
              <Plus className="h-3 w-3" />
            </button>
          </div>

          <span className="flex-1" />

          <button type="button" className={btnCls} disabled={busy} onClick={onScan}>
            {busy ? <Loader2 className="h-3 w-3 animate-spin" /> : <Play className="h-3 w-3" />}
            立即扫描
          </button>
          <button type="button" disabled={settingsM.isPending}
            onClick={() => settingsM.mutate({ auto_enabled: !autoEnabled })}
            className={`inline-flex h-7 items-center gap-1 rounded px-2.5 text-[11px] font-medium transition-colors disabled:opacity-50 ${
              autoEnabled ? 'border border-bull/30 bg-bull/10 text-bull' : 'bg-accent text-white hover:bg-accent/90'
            }`}>
            <Power className="h-3 w-3" />
            {autoEnabled ? '9:25 自动扫描：开' : '开启 9:25 自动扫描'}
          </button>
        </div>

        {/* 扫描状态 */}
        {status && status.state !== 'idle' && (
          <div className={`flex flex-wrap items-center gap-2 rounded border px-3 py-1.5 text-[11px] ${
            status.state === 'error' ? 'border-danger/30 bg-danger/10 text-danger'
              : status.state === 'partial' ? 'border-warning/30 bg-warning/10 text-warning'
                : 'border-border/60 bg-elevated/40 text-secondary'
          }`}>
            {busy && <Loader2 className="h-3 w-3 animate-spin" />}
            <span>{status.message}</span>
            {status.timings?.ready_to_pick_ms != null && (
              <span className="text-muted">就绪→出票 {(status.timings.ready_to_pick_ms / 1000).toFixed(2)}s</span>
            )}
          </div>
        )}
        {actionError && (
          <div role="alert" className="rounded border border-danger/30 bg-danger/10 px-3 py-1.5 text-[11px] text-danger">
            {actionError}
          </div>
        )}

        {/* 统计 */}
        <div className="flex flex-wrap gap-2">
          <div className="min-w-[120px] flex-1 rounded-card border border-border bg-surface/80 px-3 py-2">
            <div className="text-[10px] text-muted">出票数</div>
            <div className="mt-0.5 text-base font-semibold tabular-nums text-foreground">{picks?.items.length ?? 0}</div>
            <div className="text-[10px] text-muted">
              {picks?.picked_at ? `出票 ${picks.picked_at.slice(11, 19)}` : '—'}
              {timings?.ready_to_pick_ms != null && ` · 用时 ${(timings.ready_to_pick_ms / 1000).toFixed(2)}s`}
            </div>
          </div>
          <StatCard title="T+0" stat={picks?.stats.t0} hint={t0Hint} />
          <StatCard title={`T+1${perf.t1_date ? ` (${perf.t1_date.slice(5)})` : ''}`} stat={picks?.stats.t1} hint={t1Hint} />
          <StatCard title="总盈亏" stat={picks?.stats.total} />
        </div>

        {picks?.partial && (
          <div role="alert" className="flex items-center gap-2 rounded border border-warning/30 bg-warning/10 px-3 py-1.5 text-[11px] text-warning">
            <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
            当天出票时有 {picks.snapshot_meta?.counts?.failed_batches ?? '部分'} 批数据拉取失败，名单可能不全。
          </div>
        )}
        {picks?.source === 'recomputed' && picks.record_strategy && (
          <div className="rounded border border-border/60 bg-elevated/40 px-3 py-1.5 text-[11px] text-muted">
            当天正式出票策略是「{picks.record_strategy.name}」。下表是按「{picks.strategy?.name}」对当天快照现场重算的结果。
          </div>
        )}
        {picks?.source === 'recomputed' && !picks.record_strategy && (
          <div className="rounded border border-border/60 bg-elevated/40 px-3 py-1.5 text-[11px] text-muted">
            当天没有正式出票记录，下表按「{picks.strategy?.name}」对快照现场重算。
          </div>
        )}

        {/* 名单 */}
        <div className="overflow-x-auto rounded-card border border-border bg-surface/80">
          {picksQ.isLoading ? (
            <div className="px-4 py-6 text-xs text-muted">加载中…</div>
          ) : picksQ.isError ? (
            <div className="flex items-center gap-2 px-4 py-4 text-xs text-danger">
              <AlertTriangle className="h-4 w-4" /> 名单读取失败：{picksQ.error.message}
            </div>
          ) : !picks?.date ? (
            <div className="px-4 py-6 text-[11px] leading-relaxed text-muted">
              还没有竞价快照。开启 9:25 自动扫描，或点「立即扫描」取最近一次竞价终态。
            </div>
          ) : items.length === 0 ? (
            <div className="px-4 py-6 text-xs text-muted">
              {picks.source === 'no_snapshot' ? `${picks.date} 没有快照，无法按该策略重算。` : `${picks.date} 没有符合条件的标的。`}
            </div>
          ) : (
            <table className="w-full border-collapse text-left text-xs tabular-nums">
              <thead>
                <tr className="border-b border-border/60 text-[10px] text-muted">
                  <th className="cursor-pointer px-3 py-2 font-medium" onClick={() => onSort('rank')}>#</th>
                  <th className="px-2 py-2 font-medium">标的</th>
                  <th className="px-2 py-2 text-right font-medium">竞价价</th>
                  {COLUMNS.map(c => (
                    <th key={c.key} className="cursor-pointer select-none px-2 py-2 text-right font-medium hover:text-foreground"
                      onClick={() => onSort(c.key)}
                      aria-sort={sortKey === c.key ? (sortDesc ? 'descending' : 'ascending') : 'none'}>
                      {c.label}{sortKey === c.key ? (sortDesc ? ' ↓' : ' ↑') : ''}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {items.map(r => {
                  const tag = boardTag(r.thscode)
                  return (
                    <tr key={r.thscode}
                      onClick={() => openStockPreview({ symbol: r.thscode, name: r.name, navList })}
                      className="cursor-pointer border-b border-border/40 last:border-b-0 hover:bg-elevated/50">
                      <td className="px-3 py-2 text-muted">{r.rank}</td>
                      <td className="px-2 py-2">
                        <div className="flex items-center gap-1.5">
                          <span className="font-medium text-foreground">{r.name || r.thscode}</span>
                          <span className="text-[10px] text-muted">{r.thscode}</span>
                          {tag && <span className={`rounded border px-1 py-px text-[9px] leading-tight ${tag.color}`}>{tag.label}</span>}
                        </div>
                      </td>
                      <td className="px-2 py-2 text-right text-secondary">{fmtPrice(num(r.auction_price))}</td>
                      {COLUMNS.map(c => (
                        <td key={c.key} className={`px-2 py-2 text-right ${c.className ? c.className(r) : 'text-secondary'}`}>
                          {c.render(r)}
                        </td>
                      ))}
                    </tr>
                  )
                })}
              </tbody>
            </table>
          )}
        </div>
        <p className="text-[10px] leading-relaxed text-muted">
          T+0 = 出票日现价 / 竞价价 − 1，T+1 = 次一交易日现价 / 昨收 − 1（盘中实时，15:05 冻结）；总盈亏 = (1+T+0)×(1+T+1)−1，即 T+1 现价 / 竞价价 − 1，T+1 未到时等于 T+0。
        </p>
      </div>

      {editing && metaQ.data && (
        <StrategyEditor
          meta={metaQ.data}
          initial={editing}
          previewDate={activeDate || undefined}
          onClose={() => setEditing(null)}
          onSaved={s => { setEditing(null); settingsM.mutate({ strategy_id: s.id }) }}
          onDeleted={() => setEditing(null)}
        />
      )}
    </div>
  )
}
