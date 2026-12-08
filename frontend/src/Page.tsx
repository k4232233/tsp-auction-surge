import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlertTriangle,
  ChevronDown,
  Download,
  Loader2,
  Pencil,
  Play,
  Plus,
  Search,
  Share2,
  Sparkles,
  X,
} from 'lucide-react'
import { openStockPreview } from './host/bridge'
import { boardTag, fmtBigNum, fmtPrice, priceColorClass } from './host/format'
import { PageHeader } from './host/PageHeader'
import { CalendarDatePicker } from './CalendarDatePicker'
import { KurumiEmblem } from './KurumiEmblem'
import {
  surgeApi, surgeKeys,
  type PerfStatus, type PickItem, type PicksResult, type ScanStatus, type Stat, type Strategy,
} from './client'
import { StrategyEditor, emptyStrategy } from './StrategyEditor'

const ghostBtnCls =
  'k-btn-ghost inline-flex h-8 items-center justify-center gap-1.5 px-2.5 text-[12px] font-medium disabled:cursor-not-allowed disabled:opacity-40'
const surfaceBtnCls =
  'k-btn-surface inline-flex h-8 items-center justify-center gap-1.5 px-3 text-[12px] font-medium disabled:cursor-not-allowed disabled:opacity-40'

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

function statusChipCls(s?: PerfStatus): string {
  if (s === 'live') return 'is-live'
  if (s === 'frozen' || s === 'kline') return 'is-frozen'
  if (s === 'error') return 'is-err'
  return 'is-pending'
}

type SortKey = 'rank' | 'auction_pct' | 'auction_amount' | 'auction_yesterday_ratio_pct'
  | 'auction_volume_ratio' | 'auction_turnover_pct' | 'auction_unmatched' | 'float_market_cap'
  | 't0' | 't1' | 'total'

const QUICK_SORTS: { key: SortKey; label: string }[] = [
  { key: 'rank', label: '默认序' },
  { key: 'auction_pct', label: '竞价涨幅' },
  { key: 'auction_amount', label: '竞价额' },
  { key: 't0', label: 'T+0' },
  { key: 'total', label: '总盈亏' },
]

function onSpotlightMove(e: React.MouseEvent<HTMLDivElement>) {
  const rect = e.currentTarget.getBoundingClientRect()
  e.currentTarget.style.setProperty('--mx', `${e.clientX - rect.left}px`)
  e.currentTarget.style.setProperty('--my', `${e.clientY - rect.top}px`)
}

function StatCard({
  title,
  stat,
  hint,
  status,
  highlight,
  extraBadge,
}: {
  title: string
  stat?: Stat
  hint?: string
  status?: PerfStatus
  highlight?: boolean
  extraBadge?: string
}) {
  const winPct = stat?.win_rate != null ? Math.round(stat.win_rate * 100) : null
  const lossPct = winPct != null && (stat?.n ?? 0) > 0 ? 100 - winPct : 0
  return (
    <div
      onMouseMove={onSpotlightMove}
      className={`k-kpi-card flex min-h-[116px] flex-col justify-between px-[17px] pb-3.5 pt-[15px] ${
        highlight ? 'is-hero' : ''
      }`}
    >
      <div className="flex items-center justify-between gap-2">
        <span className="text-[11.5px] font-medium text-[#b6a8cf]">{title}</span>
        {hint ? (
          <span className={`k-kpi-status ${statusChipCls(status)} px-2 py-0.5 text-[10px] leading-tight`}>
            {hint}
          </span>
        ) : extraBadge ? (
          <span className="k-kpi-status is-speed k-num px-2 py-0.5 text-[10px] leading-tight">
            {extraBadge}
          </span>
        ) : null}
      </div>

      <div className={`k-num my-2 text-[26px] font-bold leading-none tracking-[-0.03em] ${priceColorClass(stat?.avg ?? null)}`}>
        {fmtRet(stat?.avg)}
      </div>

      <div className="flex flex-col gap-1.5">
        <div className="k-meter-track">
          <div className="k-meter-fill k-meter-win" style={{ width: `${winPct ?? 0}%` }} />
          <div className="k-meter-fill k-meter-loss" style={{ width: `${lossPct}%` }} />
        </div>
        <div className="flex items-center justify-between text-[11px] text-[#7b6e97]">
          <span>
            {highlight ? '综合胜率 ' : '胜率 '}
            <strong className="font-semibold text-[#b6a8cf]">
              {winPct == null ? '-' : `${winPct}%`}
            </strong>
          </span>
          <span>样本 {stat?.n ?? 0}</span>
        </div>
      </div>
    </div>
  )
}

function rankBadgeCls(rank: number): string {
  if (rank === 1) return 'k-rank-1'
  if (rank === 2) return 'k-rank-2'
  if (rank === 3) return 'k-rank-3'
  return 'text-[#7b6e97]'
}

function pnlPillCls(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v) || v === 0) return 'k-pnl-pill k-pnl-flat'
  return v > 0 ? 'k-pnl-pill k-pnl-bull' : 'k-pnl-pill k-pnl-bear'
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
  const [keyword, setKeyword] = useState('')
  const [editing, setEditing] = useState<Strategy | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)

  const searchRef = useRef<HTMLInputElement>(null)
  const segRef = useRef<HTMLDivElement>(null)
  const [sliderStyle, setSliderStyle] = useState<{ left: number; width: number } | null>(null)

  const metaQ = useQuery({ queryKey: surgeKeys.meta(), queryFn: surgeApi.meta, staleTime: 30_000 })
  const strategiesQ = useQuery({ queryKey: surgeKeys.strategies(), queryFn: surgeApi.strategies, staleTime: 30_000 })
  const currentId = strategiesQ.data?.current ?? metaQ.data?.settings.strategy_id ?? ''
  const strategies = strategiesQ.data?.items ?? []
  const currentStrategy = strategies.find(s => s.id === currentId)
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

  // 按 "/" 快捷键快速聚焦搜索框
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== '/' || editing) return
      const tag = (document.activeElement as HTMLElement | null)?.tagName
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return
      if (searchRef.current) {
        e.preventDefault()
        searchRef.current.focus()
      }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [editing])

  const measureSlider = useCallback(() => {
    const wrap = segRef.current
    if (!wrap) return
    const activeBtn = wrap.querySelector<HTMLButtonElement>('[data-active="true"]')
    if (!activeBtn || activeBtn.offsetWidth === 0) {
      setSliderStyle(null)
      return
    }
    setSliderStyle({ left: activeBtn.offsetLeft - 3, width: activeBtn.offsetWidth })
  }, [])

  useLayoutEffect(() => {
    measureSlider()
  }, [sortKey, sortDesc, measureSlider])

  useEffect(() => {
    window.addEventListener('resize', measureSlider)
    return () => window.removeEventListener('resize', measureSlider)
  }, [measureSlider])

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
  const busy = Boolean(status?.busy) || scanM.isPending

  const rawItems = picks?.items ?? []
  const items = useMemo(() => {
    const q = keyword.trim().toLowerCase()
    const filtered = q
      ? rawItems.filter(r =>
          r.name?.toLowerCase().includes(q)
          || r.thscode.toLowerCase().includes(q)
          || r.ticker?.toLowerCase().includes(q),
        )
      : [...rawItems]
    if (sortKey === 'rank') return sortDesc ? filtered.reverse() : filtered
    const val = (r: PickItem) => num(r[sortKey])
    return filtered.sort((a, b) => {
      const x = val(a), y = val(b)
      if (x == null && y == null) return a.rank - b.rank
      if (x == null) return 1
      if (y == null) return -1
      return sortDesc ? y - x : x - y
    })
  }, [rawItems, keyword, sortKey, sortDesc])

  const boardSplit = useMemo(() => {
    let main = 0, gem = 0, star = 0, bj = 0
    for (const r of rawItems) {
      if (/^(300|301)/.test(r.thscode)) gem++
      else if (/^688/.test(r.thscode)) star++
      else if (/\.BJ$/.test(r.thscode)) bj++
      else main++
    }
    return { main, gem, star, bj, total: Math.max(1, rawItems.length) }
  }, [rawItems])

  const bestTotal = useMemo(() => {
    const vals = rawItems.map(r => r.total).filter((v): v is number => v != null && Number.isFinite(v))
    return vals.length > 0 ? Math.max(...vals) : null
  }, [rawItems])

  const maxAbsPct = useMemo(() => {
    const vals = items.map(r => Math.abs(num(r.auction_pct) ?? 0))
    return Math.max(8, ...vals)
  }, [items])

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
  const isLive = perf.t0_status === 'live' || perf.t1_status === 'live'
  const fuyao = metaQ.data?.fuyao
  const timings = picks?.snapshot_meta?.timings

  const pulseCls = fuyao && !fuyao.available
    ? 'k-pulse-dot is-err'
    : busy
      ? 'k-pulse-dot is-busy'
      : isLive || autoEnabled
        ? 'k-pulse-dot'
        : 'k-pulse-dot is-off'

  const headerStatusText = fuyao && !fuyao.available
    ? 'fuyao 未就绪'
    : busy
      ? '竞价扫描进行中…'
      : isLive && autoEnabled
        ? '9:25:10 自动就绪 · 盘中实时'
        : isLive
          ? '盘中实时追踪'
          : autoEnabled
            ? '9:25:10 自动就绪'
            : '手动扫描模式'

  const recomputedTip = picks?.record_strategy
    ? `当天正式策略为「${picks.record_strategy.name}」，当前按「${picks.strategy?.name ?? ''}」重算`
    : `当天无正式出票记录，当前按「${picks?.strategy?.name ?? ''}」现场重算`

  const officialTip = picks?.picked_at
    ? `当天 ${picks.picked_at.slice(11, 19)} 按「${picks.strategy?.name ?? ''}」正式出票`
    : '按当天正式出票记录展示'

  return (
    <div className="relative flex h-full flex-col overflow-y-auto">
      {/* 极光 + 微建筑点阵氛围背景层 */}
      <div className="k-ambient" aria-hidden="true" />

      <div className="relative z-10 mx-auto flex w-full max-w-[1460px] flex-1 flex-col gap-3.5 px-4 py-4 sm:px-6">
        {/* ==================== 1. 顶部命令栏 ==================== */}
        <PageHeader
          icon={<KurumiEmblem className="h-10 w-10" />}
          title="竞价异动"
          tag="KURUMI"
          subtitle="9:25:10 集合竞价终态快照 · 策略实时筛选与 T+0 / T+1 收益追踪（15:05 收盘冻结）"
          status={
            <span className="k-live-pill inline-flex items-center gap-1.5 px-2.5 py-0.5 text-[11px]">
              <span className={pulseCls} />
              <span>{headerStatusText}</span>
            </span>
          }
          right={
            <>
              <button
                type="button"
                className={ghostBtnCls}
                disabled={csvM.isPending}
                onClick={() => csvM.mutate()}
                title="按当前策略导出全部日期的出票与涨跌"
              >
                {csvM.isPending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Download className="h-3.5 w-3.5" />}
                导出 CSV
              </button>
              <button
                type="button"
                className={ghostBtnCls}
                disabled={shareM.isPending}
                onClick={() => shareM.mutate()}
                title="导出为扩展包（含全部策略），对方在 设置 → 导入与备份 安装"
              >
                {shareM.isPending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Share2 className="h-3.5 w-3.5" />}
                分享扩展包
              </button>
              <span className="mx-0.5 h-[18px] w-px bg-[#e0ceff]/10" aria-hidden="true" />
              <button type="button" className={surfaceBtnCls} disabled={busy} onClick={onScan}>
                {busy
                  ? <Loader2 className="h-3.5 w-3.5 animate-spin text-[#ff8fc6]" />
                  : <Play className="h-3.5 w-3.5 text-[#ff8fc6]" />}
                立即扫描
              </button>
              <button
                type="button"
                aria-pressed={autoEnabled}
                disabled={settingsM.isPending}
                onClick={() => settingsM.mutate({ auto_enabled: !autoEnabled })}
                className={`k-btn-auto inline-flex h-8 items-center gap-2 pl-2.5 pr-3 text-[12px] font-medium disabled:cursor-not-allowed disabled:opacity-50 ${
                  autoEnabled ? 'is-on' : ''
                }`}
              >
                <span className="k-switch-track" aria-hidden="true">
                  <span className="k-switch-thumb" />
                </span>
                <span>9:25:10 自动扫描</span>
              </button>
            </>
          }
        />

        {/* 数据源 / 扫描 / 错误横幅 */}
        {fuyao && !fuyao.available && (
          <div role="alert" className="k-banner-warn flex items-center gap-2 px-3.5 py-2 text-[12px]">
            <AlertTriangle className="h-4 w-4 shrink-0 text-[#fbbf24]" />
            <span>fuyao 数据源未就绪：{fuyao.message}。请在 设置 → 数据源 配置 API Key。</span>
          </div>
        )}
        {status && status.state !== 'idle' && (
          <div className={`flex flex-wrap items-center justify-between gap-2 px-3.5 py-2 text-[12px] ${
            status.state === 'error'
              ? 'k-banner-err'
              : status.state === 'partial'
                ? 'k-banner-warn'
                : 'k-banner-info'
          }`}>
            <span className="inline-flex items-center gap-2">
              {busy && <Loader2 className="h-3.5 w-3.5 animate-spin text-[#ff66b2]" />}
              <span>{status.message}</span>
            </span>
            {status.timings?.ready_to_pick_ms != null && (
              <span className="k-num text-[11px] text-[#ff8fc6]">
                就绪→出票 {(status.timings.ready_to_pick_ms / 1000).toFixed(2)}s
              </span>
            )}
          </div>
        )}
        {actionError && (
          <div role="alert" className="k-banner-err flex items-center gap-2 px-3.5 py-2 text-[12px]">
            <AlertTriangle className="h-4 w-4 shrink-0 text-[#ff4d7d]" />
            <span>{actionError}</span>
          </div>
        )}

        {/* ==================== 2. 轻量悬浮控制条 ==================== */}
        <section className="k-anim-2 relative z-20 flex flex-wrap items-center justify-between gap-3 px-0.5">
          <div className="flex flex-wrap items-center gap-2.5">
            <span className="text-[11.5px] font-medium text-[#7b6e97]">交易日</span>
            <CalendarDatePicker dates={dates} value={activeDate} onChange={setDate} />

            {picks?.source === 'official' && (
              <div className="k-source-wrap">
                <span
                  className="k-source-tag is-official inline-flex h-6 items-center px-2.5 text-[11px]"
                  title={officialTip}
                >
                  正式出票
                </span>
                <div className="k-tooltip" role="tooltip">{officialTip}</div>
              </div>
            )}
            {picks?.source === 'recomputed' && (
              <div className="k-source-wrap">
                <span
                  className="k-source-tag is-recomputed inline-flex h-6 items-center px-2.5 text-[11px]"
                  title={recomputedTip}
                >
                  快照重算
                </span>
                <div className="k-tooltip" role="tooltip">{recomputedTip}</div>
              </div>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <span className="text-[11.5px] font-medium text-[#7b6e97]">出票策略</span>
            <div className="relative inline-flex items-center">
              <select
                aria-label="出票策略"
                className="k-select h-8 min-w-[172px] cursor-pointer pl-3 pr-8 text-[12px] font-semibold disabled:cursor-not-allowed disabled:opacity-50"
                value={currentId}
                disabled={settingsM.isPending}
                onChange={e => settingsM.mutate({ strategy_id: e.target.value })}
              >
                {strategies.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}
              </select>
              <ChevronDown className="pointer-events-none absolute right-2.5 h-3.5 w-3.5 text-[#7b6e97]" />
            </div>
            <button
              type="button"
              aria-label="编辑策略"
              className={surfaceBtnCls}
              disabled={!metaQ.data || !currentStrategy}
              onClick={() => setEditing(currentStrategy ?? null)}
            >
              <Pencil className="h-3.5 w-3.5" />
              编辑
            </button>
            <button
              type="button"
              aria-label="新建策略"
              className={surfaceBtnCls}
              disabled={!metaQ.data}
              onClick={() => setEditing(emptyStrategy())}
            >
              <Plus className="h-3.5 w-3.5 text-[#ff8fc6]" />
              新建
            </button>
          </div>
        </section>

        {/* ==================== 3. Bento 指标总览 ==================== */}
        <section className="k-anim-2 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {/* 出票数 */}
          <div
            onMouseMove={onSpotlightMove}
            className="k-kpi-card flex min-h-[116px] flex-col justify-between px-[17px] pb-3.5 pt-[15px]"
          >
            <div className="flex items-center justify-between gap-2">
              <span className="text-[11.5px] font-medium text-[#b6a8cf]">出票数</span>
              {timings?.ready_to_pick_ms != null && (
                <span className="k-kpi-status is-speed k-num px-2 py-0.5 text-[10px] leading-tight">
                  {(timings.ready_to_pick_ms / 1000).toFixed(2)}s
                </span>
              )}
            </div>

            <div className="my-2 flex items-baseline gap-1.5">
              <span className="k-num text-[26px] font-bold leading-none tracking-[-0.03em] text-[#f7f3ff]">
                {rawItems.length}
              </span>
              <span className="text-[12px] font-medium text-[#7b6e97]">只标的</span>
            </div>

            <div className="flex flex-col gap-1.5">
              <div className="k-meter-track">
                {rawItems.length > 0 && (
                  <>
                    <div className="k-meter-fill bg-[#ff66b2]" style={{ width: `${(boardSplit.main / boardSplit.total) * 100}%` }} />
                    <div className="k-meter-fill bg-[#fbbf24]" style={{ width: `${(boardSplit.gem / boardSplit.total) * 100}%` }} />
                    <div className="k-meter-fill bg-[#38bdf8]" style={{ width: `${(boardSplit.star / boardSplit.total) * 100}%` }} />
                    <div className="k-meter-fill bg-[#c084fc]" style={{ width: `${(boardSplit.bj / boardSplit.total) * 100}%` }} />
                  </>
                )}
              </div>
              <div className="flex items-center justify-between gap-2 text-[11px] text-[#7b6e97]">
                <span className="truncate">
                  {picks?.picked_at ? `出票 ${picks.picked_at.slice(11, 19)}` : '—'}
                </span>
                {rawItems.length > 0 && (
                  <span className="shrink-0">
                    主板 {boardSplit.main}
                    {boardSplit.gem > 0 ? ` · 创 ${boardSplit.gem}` : ''}
                    {boardSplit.star > 0 ? ` · 科 ${boardSplit.star}` : ''}
                    {boardSplit.bj > 0 ? ` · 北 ${boardSplit.bj}` : ''}
                  </span>
                )}
              </div>
            </div>
          </div>

          <StatCard title="T+0 均值" stat={picks?.stats.t0} hint={t0Hint} status={perf.t0_status} />
          <StatCard
            title={`T+1${perf.t1_date ? ` (${perf.t1_date.slice(5)})` : ''}`}
            stat={picks?.stats.t1}
            hint={t1Hint}
            status={perf.t1_status}
          />
          <StatCard
            title="总盈亏均值"
            stat={picks?.stats.total}
            highlight
            extraBadge={bestTotal != null ? `最高 ${fmtRet(bestTotal)}` : undefined}
          />
        </section>

        {/* 数据不完整告警 */}
        {picks?.partial && (
          <div role="alert" className="k-banner-warn flex items-center gap-2 px-3.5 py-2 text-[12px]">
            <AlertTriangle className="h-4 w-4 shrink-0 text-[#fbbf24]" />
            <span>当天出票时有 {picks.snapshot_meta?.counts?.failed_batches ?? '部分'} 批数据拉取失败，名单可能不全。</span>
          </div>
        )}

        {/* ==================== 4. 精密出票明细表 ==================== */}
        <section className="k-table-card k-anim-3 flex min-h-0 flex-1 flex-col">
          {/* 表格工具栏 */}
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#e0ceff]/10 px-4 py-3">
            <div className="flex min-w-0 items-center gap-2.5">
              <span className="k-accent-orb" />
              <h2 className="shrink-0 text-[14px] font-bold tracking-[-0.01em] text-[#f7f3ff]">
                竞价出票明细
              </h2>
              <span className="k-num rounded-full border border-[#e0ceff]/10 bg-white/[0.05] px-2 py-0.5 text-[11px] font-semibold text-[#b6a8cf]">
                {keyword.trim() ? `${items.length} / ${rawItems.length}` : rawItems.length}
              </span>
              {currentStrategy?.description && (
                <span
                  className="hidden max-w-[360px] truncate text-[11.5px] text-[#7b6e97] xl:inline"
                  title={currentStrategy.description}
                >
                  {currentStrategy.description}
                </span>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-2.5">
              {/* 滑动胶囊分段排序器 */}
              <div ref={segRef} className="k-seg-control">
                {sliderStyle && (
                  <div
                    className="k-seg-slider"
                    style={{
                      width: `${sliderStyle.width}px`,
                      transform: `translateX(${sliderStyle.left}px)`,
                    }}
                  />
                )}
                {QUICK_SORTS.map(opt => {
                  const active = sortKey === opt.key
                  return (
                    <button
                      key={opt.key}
                      type="button"
                      data-active={active ? 'true' : 'false'}
                      onClick={() => onSort(opt.key)}
                      className={`k-seg-btn px-2.5 py-1 text-[11.5px] font-medium ${active ? 'is-active' : ''}`}
                    >
                      {opt.label}
                      {active && opt.key !== 'rank' ? (sortDesc ? ' ↓' : ' ↑') : ''}
                    </button>
                  )
                })}
              </div>

              {/* 紧凑搜索框 */}
              {rawItems.length > 0 && (
                <div className="relative inline-flex items-center">
                  <Search className="pointer-events-none absolute left-2.5 h-3.5 w-3.5 text-[#7b6e97]" />
                  <input
                    ref={searchRef}
                    type="text"
                    value={keyword}
                    onChange={e => setKeyword(e.target.value)}
                    placeholder="搜索代码或名称…"
                    aria-label="筛选标的"
                    className="k-search-input h-[30px] w-[176px] pl-8 pr-7 text-[12px] focus:w-[216px]"
                  />
                  {keyword ? (
                    <button
                      type="button"
                      aria-label="清空筛选"
                      onClick={() => setKeyword('')}
                      className="absolute right-1.5 flex h-[18px] w-[18px] items-center justify-center rounded-full bg-white/10 text-[#b6a8cf] transition-colors hover:bg-[#ff66b2]/30 hover:text-white"
                    >
                      <X className="h-2.5 w-2.5" />
                    </button>
                  ) : (
                    <span className="k-num pointer-events-none absolute right-2 rounded border border-[#e0ceff]/10 bg-white/[0.04] px-1 text-[10px] leading-4 text-[#7b6e97]">
                      /
                    </span>
                  )}
                </div>
              )}
            </div>
          </div>

          {/* 表格滚动主体 */}
          <div className="max-h-[calc(100vh-340px)] min-h-[240px] flex-1 overflow-auto">
            {picksQ.isLoading ? (
              <div className="flex h-56 items-center justify-center gap-2 text-xs text-[#b6a8cf]">
                <Loader2 className="h-4 w-4 animate-spin text-[#ff66b2]" />
                <span>加载中…</span>
              </div>
            ) : picksQ.isError ? (
              <div className="flex h-56 items-center justify-center gap-2 px-4 text-xs text-[#ff4d7d]">
                <AlertTriangle className="h-4 w-4" />
                <span>名单读取失败：{picksQ.error.message}</span>
              </div>
            ) : !picks?.date ? (
              <div className="flex h-56 flex-col items-center justify-center gap-3 px-6 text-center">
                <div className="flex h-11 w-11 items-center justify-center rounded-full border border-[#ff66b2]/30 bg-[#ff66b2]/10">
                  <Sparkles className="h-5 w-5 text-[#ff8fc6]" />
                </div>
                <p className="text-[12.5px] leading-relaxed text-[#b6a8cf]">
                  还没有竞价快照。开启 9:25:10 自动扫描，或点「立即扫描」取最近一次竞价终态。
                </p>
              </div>
            ) : rawItems.length === 0 ? (
              <div className="flex h-52 items-center justify-center px-4 text-xs text-[#7b6e97]">
                {picks.source === 'no_snapshot' ? `${picks.date} 没有快照，无法按该策略重算。` : `${picks.date} 没有符合条件的标的。`}
              </div>
            ) : items.length === 0 ? (
              <div className="flex h-48 flex-col items-center justify-center gap-2.5 px-4 text-xs text-[#7b6e97]">
                <span>未找到匹配「{keyword}」的标的</span>
                <button type="button" className={surfaceBtnCls} onClick={() => setKeyword('')}>
                  清空筛选
                </button>
              </div>
            ) : (
              <table className="k-grid k-num">
                <thead>
                  <tr className="text-[11px] font-semibold tracking-[0.02em]">
                    <th
                      className={`k-sticky-1 cursor-pointer px-2 py-2.5 transition-colors hover:text-[#f7f3ff] ${
                        sortKey === 'rank' ? 'text-[#ff8fc6]' : ''
                      }`}
                      onClick={() => onSort('rank')}
                    >
                      #
                    </th>
                    <th className="k-sticky-2 px-3 py-2.5">标的</th>
                    <th className="px-3 py-2.5 text-right">竞价价</th>
                    {(
                      [
                        ['auction_pct', '竞价涨幅', false],
                        ['auction_amount', '竞价额', false],
                        ['auction_yesterday_ratio_pct', '昨比', false],
                        ['auction_volume_ratio', '量比', false],
                        ['auction_turnover_pct', '换手', false],
                        ['auction_unmatched', '未匹配', false],
                        ['float_market_cap', '流通市值', false],
                        ['t0', 'T+0', true],
                        ['t1', 'T+1', true],
                        ['total', '总盈亏', true],
                      ] as [SortKey, string, boolean][]
                    ).map(([key, label, isPerf]) => (
                      <th
                        key={key}
                        onClick={() => onSort(key)}
                        aria-sort={sortKey === key ? (sortDesc ? 'descending' : 'ascending') : 'none'}
                        className={`cursor-pointer px-3 py-2.5 text-right transition-colors hover:text-[#f7f3ff] ${
                          isPerf ? 'k-perf-head' : ''
                        } ${key === 't0' ? 'k-perf-start' : ''} ${
                          key === 'total' ? 'pr-4' : ''
                        } ${sortKey === key ? 'text-[#ff8fc6]' : ''}`}
                      >
                        {label}{sortKey === key ? (sortDesc ? ' ↓' : ' ↑') : ''}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {items.map((r, rowIdx) => {
                    const tag = boardTag(r.thscode)
                    const pctNum = num(r.auction_pct)
                    const pctW = pctNum != null
                      ? Math.min(100, Math.max(10, (Math.abs(pctNum) / maxAbsPct) * 100))
                      : 0
                    const vr = num(r.auction_volume_ratio)
                    const unm = num(r.auction_unmatched)
                    return (
                      <tr
                        key={r.thscode}
                        onClick={() => openStockPreview({ symbol: r.thscode, name: r.name, navList })}
                        className="k-row-anim cursor-pointer text-[12.5px] text-[#b6a8cf]"
                        style={{ animationDelay: `${Math.min(rowIdx * 16, 200)}ms` }}
                      >
                        <td className="k-sticky-1 px-2 py-2.5">
                          <span className={`inline-flex h-[22px] min-w-[22px] items-center justify-center rounded-[7px] px-1 text-[11px] font-bold ${rankBadgeCls(r.rank)}`}>
                            {String(r.rank).padStart(2, '0')}
                          </span>
                        </td>
                        <td className="k-sticky-2 px-3 py-2">
                          <div className="flex flex-col gap-0.5">
                            <div className="flex items-center gap-1.5">
                              <span className="font-sans text-[13px] font-semibold tracking-[-0.01em] text-[#f7f3ff]">
                                {r.name || r.thscode}
                              </span>
                              {tag && (
                                <span className={`rounded border px-1 font-sans text-[9.5px] font-bold leading-[15px] ${tag.color}`}>
                                  {tag.label}
                                </span>
                              )}
                            </div>
                            <span className="text-[10.5px] text-[#7b6e97]">{r.thscode}</span>
                          </div>
                        </td>
                        <td className="px-3 py-2 text-right font-medium text-[#e9e0fb]">
                          {fmtPrice(num(r.auction_price))}
                        </td>
                        <td className="px-3 py-2 text-right">
                          <div className="inline-flex min-w-[60px] flex-col items-end gap-[3px]">
                            <span className={`font-bold ${priceColorClass(pctNum)}`}>
                              {fmtRawPct(r.auction_pct)}
                            </span>
                            {pctNum != null && (
                              <div className="flex h-[2.5px] w-[50px] justify-end overflow-hidden rounded-full bg-white/[0.06]">
                                <div
                                  className="h-full rounded-full opacity-75"
                                  style={{
                                    width: `${pctW}%`,
                                    background: pctNum >= 0 ? '#ff4d7d' : '#2ee6a8',
                                  }}
                                />
                              </div>
                            )}
                          </div>
                        </td>
                        <td className="px-3 py-2 text-right">{fmtBigNum(num(r.auction_amount))}</td>
                        <td className="px-3 py-2 text-right">{fmtRawPct(r.auction_yesterday_ratio_pct)}</td>
                        <td className="px-3 py-2 text-right">{vr == null ? '-' : vr.toFixed(2)}</td>
                        <td className="px-3 py-2 text-right">{fmtRawPct(r.auction_turnover_pct)}</td>
                        <td className={`px-3 py-2 text-right ${unm == null ? '' : priceColorClass(unm)}`}>
                          {fmtBigNum(unm)}
                        </td>
                        <td className="px-3 py-2 text-right">{fmtBigNum(num(r.float_market_cap))}</td>
                        <td className={`k-perf-start px-3 py-2 text-right font-semibold ${priceColorClass(r.t0)}`}>
                          {fmtRet(r.t0)}
                        </td>
                        <td className={`px-3 py-2 text-right font-semibold ${priceColorClass(r.t1)}`}>
                          {fmtRet(r.t1)}
                        </td>
                        <td className="py-2 pl-3 pr-4 text-right">
                          <span className={pnlPillCls(r.total)}>{fmtRet(r.total)}</span>
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            )}
          </div>

          {/* 底栏说明 */}
          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[#e0ceff]/10 bg-[#0c0815]/45 px-4 py-2.5 text-[11px] text-[#7b6e97]">
            <span>
              T+0 = 出票日现价 / 竞价价 − 1 · T+1 = 次一交易日现价 / 昨收 − 1（盘中实时，15:05 冻结）· 总盈亏 = (1+T+0)×(1+T+1)−1
            </span>
            <span className="hidden sm:inline">点击任意行打开个股详情</span>
          </div>
        </section>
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
