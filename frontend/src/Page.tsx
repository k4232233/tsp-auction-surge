import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlertTriangle,
  BarChart3,
  ChevronDown,
  Columns3,
  Download,
  Loader2,
  Pencil,
  Play,
  Plus,
  RotateCcw,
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
  type PerfStatus, type PickItem, type PicksResult, type ScanStatus, type SignalBadge,
  type Stat, type Strategy,
} from './client'
import { StrategyEditor, emptyStrategy } from './StrategyEditor'

const ghostBtnCls =
  'k-btn-ghost inline-flex h-8 items-center justify-center gap-1.5 px-2.5 text-[12px] font-medium disabled:cursor-not-allowed disabled:opacity-40'
const surfaceBtnCls =
  'k-btn-surface inline-flex h-8 items-center justify-center gap-1.5 px-3 text-[12px] font-medium disabled:cursor-not-allowed disabled:opacity-40'

/** 保留后端 /share/package 能力，默认隐藏前端「分享扩展包」按钮入口 */
const SHOW_SHARE_PACKAGE_BTN: boolean = false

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

/** 带符号百分数 (+1.23% / -0.45%) */
function fmtSignedPct(v: number | null): string {
  if (v == null || !Number.isFinite(v)) return '-'
  return `${v > 0 ? '+' : ''}${v.toFixed(2)}%`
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

type SortKey =
  | 'rank'
  | 'alpha_score'
  | 'auction_price'
  | 'auction_pct'
  | 'rel_concept_open'
  | 'rel_ind_open'
  | 'concept_rel_open'
  | 'concept_mean_rel_open'
  | 'concept_open_median'
  | 'concept_rel_median'
  | 'rel_concept_median'
  | 'concept_red_ratio'
  | 'concept_strong_ratio'
  | 'concept_near_limit_ratio'
  | 'ind_rel_open'
  | 'ind_open_median'
  | 'ind_rel_median'
  | 'rel_ind_median'
  | 'ind_red_ratio'
  | 'ind_strong_ratio'
  | 'ind_near_limit_ratio'
  | 'auction_delta_pct'
  | 'auction_amount'
  | 'calc_vol_ratio'
  | 'auction_yesterday_ratio_pct'
  | 'auction_volume_ratio'
  | 'auction_turnover_pct'
  | 'auction_unmatched'
  | 'unmatched_amount'
  | 'float_market_cap'
  | 'prev_pct'
  | 'ret_10d'
  | 'ma5_ma20_spread'
  | 'touch_lu_10d'
  | 'prev_turnover'
  | 'mkt_red_ratio'
  | 'prev_lu_open_prem'
  | 't0'
  | 't1'
  | 'total'

type OptionalColKey =
  | 'top_concept'
  | 'industry'
  | 'alpha_score'
  | 'auction_price'
  | 'auction_pct'
  | 'rel_concept_open'
  | 'rel_ind_open'
  | 'concept_rel_open'
  | 'concept_mean_rel_open'
  | 'concept_open_median'
  | 'concept_rel_median'
  | 'rel_concept_median'
  | 'concept_red_ratio'
  | 'concept_strong_ratio'
  | 'concept_near_limit_ratio'
  | 'ind_rel_open'
  | 'ind_open_median'
  | 'ind_rel_median'
  | 'rel_ind_median'
  | 'ind_red_ratio'
  | 'ind_strong_ratio'
  | 'ind_near_limit_ratio'
  | 'auction_delta_pct'
  | 'auction_amount'
  | 'calc_vol_ratio'
  | 'prev_pct'
  | 'ret_10d'
  | 'ma5_ma20_spread'
  | 'touch_lu_10d'
  | 'prev_turnover'
  | 'mkt_red_ratio'
  | 'prev_lu_open_prem'
  | 'auction_yesterday_ratio_pct'
  | 'auction_volume_ratio'
  | 'auction_turnover_pct'
  | 'auction_unmatched'
  | 'unmatched_amount'
  | 'float_market_cap'

interface ColDef {
  key: OptionalColKey
  label: string
  sortKey?: SortKey
  align?: 'left' | 'right'
  defaultVisible: boolean
  title?: string
}

const ALL_MIDDLE_COLS: ColDef[] = [
  { key: 'top_concept', label: '领涨概念', align: 'left', defaultVisible: true, title: '当日综合热度最强的清洗后细分题材概念（8~150只成分股，无细分概念时回退显示所属行业）' },
  { key: 'industry', label: '所属行业', align: 'left', defaultVisible: false, title: '同花顺所属行业' },
  { key: 'alpha_score', label: '综合分', sortKey: 'alpha_score', defaultVisible: true, title: '行业+概念双共振、相对板块折溢价、筹码稳定度、流动性保护与盘口承接的 10~98 综合分' },
  { key: 'auction_price', label: '竞价价', sortKey: 'auction_price', defaultVisible: false },
  { key: 'auction_pct', label: '竞价涨幅', sortKey: 'auction_pct', defaultVisible: true },
  { key: 'rel_concept_open', label: '相对概念', sortKey: 'rel_concept_open', defaultVisible: true, title: '个股竞价涨幅 − 领涨概念截尾均值(±5%)（负值代表相对强势概念折价）' },
  { key: 'rel_ind_open', label: '相对行业', sortKey: 'rel_ind_open', defaultVisible: false, title: '个股竞价涨幅 − 所属行业截尾均值(±5%)（负值代表相对强行业折价）' },
  { key: 'concept_rel_open', label: '概念强弱', sortKey: 'concept_rel_open', defaultVisible: false, title: '领涨概念截尾均值 − 全市场截尾均值' },
  { key: 'concept_mean_rel_open', label: '概念综合', sortKey: 'concept_mean_rel_open', defaultVisible: false, title: '该股全部清洗后细分概念的截尾均值平均 − 全市场截尾均值' },
  { key: 'concept_open_median', label: '概念收缩中位', sortKey: 'concept_open_median', defaultVisible: false, title: '领涨概念小样本贝叶斯收缩后的标准中位数竞价涨幅 (k=8)' },
  { key: 'concept_rel_median', label: '概念中位强弱', sortKey: 'concept_rel_median', defaultVisible: false, title: '领涨概念收缩中位数 − 全市场竞价中位数 (V2)' },
  { key: 'rel_concept_median', label: '相对概念中位', sortKey: 'rel_concept_median', defaultVisible: false, title: '个股竞价涨幅 − 领涨概念收缩中位数 (V2，负值为相对折价)' },
  { key: 'concept_red_ratio', label: '概念红盘率', sortKey: 'concept_red_ratio', defaultVisible: false, title: '领涨概念内 9:25 竞价涨幅 > 0 的有效股占比' },
  { key: 'concept_strong_ratio', label: '概念强势率', sortKey: 'concept_strong_ratio', defaultVisible: false, title: '领涨概念内 9:25 竞价涨幅 ≥ 1.5% 的有效股占比' },
  { key: 'concept_near_limit_ratio', label: '概念涨停共振', sortKey: 'concept_near_limit_ratio', defaultVisible: false, title: '领涨概念内接近涨停 (≥ 0.8×板块涨跌幅限制) 的有效股占比' },
  { key: 'ind_rel_open', label: '行业强弱', sortKey: 'ind_rel_open', defaultVisible: false, title: '所属行业截尾均值 − 全市场截尾均值' },
  { key: 'ind_open_median', label: '行业收缩中位', sortKey: 'ind_open_median', defaultVisible: false, title: '所属行业小样本贝叶斯收缩后的标准中位数竞价涨幅 (k=8)' },
  { key: 'ind_rel_median', label: '行业中位强弱', sortKey: 'ind_rel_median', defaultVisible: false, title: '所属行业收缩中位数 − 全市场竞价中位数 (V2)' },
  { key: 'rel_ind_median', label: '相对行业中位', sortKey: 'rel_ind_median', defaultVisible: false, title: '个股竞价涨幅 − 所属行业收缩中位数 (V2，负值为相对折价)' },
  { key: 'ind_red_ratio', label: '行业红盘率', sortKey: 'ind_red_ratio', defaultVisible: false, title: '所属行业内 9:25 竞价涨幅 > 0 的有效股占比' },
  { key: 'ind_strong_ratio', label: '行业强势率', sortKey: 'ind_strong_ratio', defaultVisible: false, title: '所属行业内 9:25 竞价涨幅 ≥ 1.5% 的有效股占比' },
  { key: 'ind_near_limit_ratio', label: '行业涨停共振', sortKey: 'ind_near_limit_ratio', defaultVisible: false, title: '所属行业内接近涨停 (≥ 0.8×板块涨跌幅限制) 的有效股占比' },
  { key: 'auction_delta_pct', label: '9:20→9:25', sortKey: 'auction_delta_pct', defaultVisible: true, title: '不可撤单阶段竞价演变（9:25 涨幅 − 9:20 涨幅）' },
  { key: 'auction_amount', label: '竞价额', sortKey: 'auction_amount', defaultVisible: true },
  { key: 'calc_vol_ratio', label: '竞价量比', sortKey: 'calc_vol_ratio', defaultVisible: true, title: '竞价量(手) × 240 / 前 5 个有效交易日日均成交量(手)' },
  { key: 'unmatched_amount', label: '未匹配额', sortKey: 'unmatched_amount', defaultVisible: true, title: '未匹配量(手) × 100 × 竞价价（正数偏买盘抢筹，负数偏卖盘压单）' },
  { key: 'prev_pct', label: '昨涨 / 板', sortKey: 'prev_pct', defaultVisible: true },
  { key: 'ret_10d', label: '10日涨幅', sortKey: 'ret_10d', defaultVisible: false, title: '昨收较 10 个交易日前收盘累计涨幅（强动量龙头筛选）' },
  { key: 'ma5_ma20_spread', label: 'MA5/20差', sortKey: 'ma5_ma20_spread', defaultVisible: false, title: '(昨MA5 / 昨MA20 − 1) × 100%，正值代表 5 日线位于 20 日线上方多头排列' },
  { key: 'touch_lu_10d', label: '10日触板', sortKey: 'touch_lu_10d', defaultVisible: false, title: '近 10 个交易日盘中触及或封住涨停板次数（由日K OHLC 独立计算，含主板/双创）' },
  { key: 'prev_turnover', label: '昨换手', sortKey: 'prev_turnover', defaultVisible: false },
  { key: 'mkt_red_ratio', label: '大盘红盘率', sortKey: 'mkt_red_ratio', defaultVisible: false, title: '当日 9:25 全市场有效股竞价红盘占比（可用于右侧策略盘前情绪门控）' },
  { key: 'prev_lu_open_prem', label: '昨板今溢价', sortKey: 'prev_lu_open_prem', defaultVisible: false, title: '昨日涨停股在今日 9:25 的平均竞价涨幅（短线接力生态温度计）' },
  { key: 'auction_yesterday_ratio_pct', label: '昨比', sortKey: 'auction_yesterday_ratio_pct', defaultVisible: false },
  { key: 'auction_volume_ratio', label: '接口量比', sortKey: 'auction_volume_ratio', defaultVisible: false },
  { key: 'auction_turnover_pct', label: '竞价换手', sortKey: 'auction_turnover_pct', defaultVisible: false },
  { key: 'auction_unmatched', label: '未匹配量', sortKey: 'auction_unmatched', defaultVisible: false },
  { key: 'float_market_cap', label: '流通市值', sortKey: 'float_market_cap', defaultVisible: false },
]

const DEFAULT_VISIBLE_COLS = new Set<OptionalColKey>(
  ALL_MIDDLE_COLS.filter(c => c.defaultVisible).map(c => c.key),
)
const COLS_STORAGE_KEY = 'tsp-as-visible-cols-v4'

function loadVisibleCols(): Set<OptionalColKey> {
  try {
    const raw = window.localStorage.getItem(COLS_STORAGE_KEY)
    if (!raw) return new Set(DEFAULT_VISIBLE_COLS)
    const arr = JSON.parse(raw)
    if (Array.isArray(arr)) {
      const valid = new Set(ALL_MIDDLE_COLS.map(c => c.key))
      const picked = arr.filter((k): k is OptionalColKey => typeof k === 'string' && valid.has(k as OptionalColKey))
      if (picked.length > 0) return new Set(picked)
    }
  } catch { /* ignore storage errors */ }
  return new Set(DEFAULT_VISIBLE_COLS)
}

const SIGNAL_ORDER = [
  '首板弱转强', '连板加速', '断板反包', '竞价弱转强', '大单抢筹', '放量点火', '强势补涨',
  '竞价强转弱', '大单压盘', '核按钮风险', '高位破位', '追高警示', '爆量分歧',
]
const RISK_SIGNALS = new Set([
  '竞价强转弱', '大单压盘', '核按钮风险', '高位破位', '追高警示', '爆量分歧',
])

const QUICK_SORTS: { key: SortKey; label: string }[] = [
  { key: 'rank', label: '默认序' },
  { key: 'alpha_score', label: '综合分' },
  { key: 'auction_pct', label: '竞价涨幅' },
  { key: 'rel_concept_open', label: '相对概念' },
  { key: 'rel_ind_open', label: '相对行业' },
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
        highlight ? 'is-total' : ''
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
          {winPct != null && (
            <>
              <div
                className="k-meter-fill"
                style={{
                  width: `${winPct}%`,
                  background: 'linear-gradient(90deg, #ff66b2, #ff4d7d)',
                }}
              />
              {lossPct > 0 && (
                <div
                  className="k-meter-fill opacity-50"
                  style={{ width: `${lossPct}%`, background: '#2ee6a8' }}
                />
              )}
            </>
          )}
        </div>
        <div className="k-num flex items-center justify-between text-[11px] text-[#7b6e97]">
          <span>胜率 {winPct == null ? '-' : `${winPct}%`}</span>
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

function rowSignals(r: PickItem): SignalBadge[] {
  if (!Array.isArray(r.signals)) return []
  return r.signals.filter(
    (s): s is SignalBadge => Boolean(s && typeof s === 'object' && typeof s.label === 'string'),
  )
}

/** 排序展示信号: 风控警示靠前提醒，最多直接展示 3 个，其余折叠为 +N */
function orderedSignals(sigs: SignalBadge[]): SignalBadge[] {
  if (sigs.length <= 1) return sigs
  return [...sigs].sort((a, b) => {
    if (a.kind !== b.kind) return a.kind === 'risk' ? -1 : 1
    return SIGNAL_ORDER.indexOf(a.label) - SIGNAL_ORDER.indexOf(b.label)
  })
}

function inAuctionWindow(): boolean {
  const parts = new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Asia/Shanghai', hour: '2-digit', minute: '2-digit', hour12: false,
  }).format(new Date())
  return parts >= '09:20' && parts <= '09:31'
}

export function AuctionSurgePage() {
  const qc = useQueryClient()
  const [date, setDate] = useState('')
  const [sortKey, setSortKey] = useState<SortKey>('rank')
  const [sortDesc, setSortDesc] = useState(false)
  const [keyword, setKeyword] = useState('')
  const [activeSignal, setActiveSignal] = useState<string | null>(null)
  const [visibleCols, setVisibleCols] = useState<Set<OptionalColKey>>(() => loadVisibleCols())
  const [colMenuOpen, setColMenuOpen] = useState(false)
  const [editing, setEditing] = useState<{ strategy: Strategy; autoBacktest?: boolean } | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const searchRef = useRef<HTMLInputElement>(null)
  const segRef = useRef<HTMLDivElement>(null)
  const colMenuRef = useRef<HTMLDivElement>(null)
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

  // 切换日期或策略时重置信号筛选
  useEffect(() => {
    setActiveSignal(null)
  }, [date, currentId])

  // 快捷键 `/` 聚焦搜索框，`Esc` 清空搜索或关闭列菜单
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName
      if (e.key === '/' && tag !== 'INPUT' && tag !== 'TEXTAREA' && tag !== 'SELECT') {
        e.preventDefault()
        searchRef.current?.focus()
      } else if (e.key === 'Escape') {
        if (colMenuOpen) setColMenuOpen(false)
        else if (document.activeElement === searchRef.current) {
          setKeyword('')
          searchRef.current?.blur()
        }
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [colMenuOpen])

  // 点击外部关闭列设置浮层
  useEffect(() => {
    if (!colMenuOpen) return
    const onDown = (e: MouseEvent) => {
      if (colMenuRef.current && !colMenuRef.current.contains(e.target as Node)) {
        setColMenuOpen(false)
      }
    }
    document.addEventListener('mousedown', onDown)
    return () => document.removeEventListener('mousedown', onDown)
  }, [colMenuOpen])

  const syncSlider = useCallback(() => {
    const wrap = segRef.current
    if (!wrap) return
    const activeBtn = wrap.querySelector<HTMLButtonElement>('button[data-active="true"]')
    if (!activeBtn) {
      setSliderStyle(null)
      return
    }
    setSliderStyle({ left: activeBtn.offsetLeft, width: activeBtn.offsetWidth })
  }, [])

  useLayoutEffect(() => {
    syncSlider()
  }, [sortKey, sortDesc, syncSlider])

  useEffect(() => {
    window.addEventListener('resize', syncSlider)
    return () => window.removeEventListener('resize', syncSlider)
  }, [syncSlider])

  const toggleCol = (key: OptionalColKey) => {
    setVisibleCols(prev => {
      const next = new Set(prev)
      if (next.has(key)) next.delete(key)
      else next.add(key)
      try { window.localStorage.setItem(COLS_STORAGE_KEY, JSON.stringify([...next])) } catch { /* ignore */ }
      return next
    })
  }

  const resetCols = () => {
    const next = new Set(DEFAULT_VISIBLE_COLS)
    setVisibleCols(next)
    try { window.localStorage.removeItem(COLS_STORAGE_KEY) } catch { /* ignore */ }
  }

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

  const rawItems = useMemo(() => picks?.items ?? [], [picks?.items])

  const localSignalCounts = useMemo(() => {
    const counts: Record<string, number> = {}
    for (const r of rawItems) {
      for (const s of rowSignals(r)) {
        counts[s.label] = (counts[s.label] ?? 0) + 1
      }
    }
    return counts
  }, [rawItems])

  const presentSignals = useMemo(
    () => SIGNAL_ORDER.filter(lbl => (localSignalCounts[lbl] ?? 0) > 0),
    [localSignalCounts],
  )

  const items = useMemo(() => {
    const q = keyword.trim().toLowerCase()
    let list = rawItems
    if (activeSignal) {
      list = list.filter(r => rowSignals(r).some(s => s.label === activeSignal))
    }
    if (q) {
      list = list.filter(r =>
        r.name?.toLowerCase().includes(q)
        || r.thscode.toLowerCase().includes(q)
        || r.ticker?.toLowerCase().includes(q)
        || String(r.top_concept ?? '').toLowerCase().includes(q)
        || String(r.industry ?? '').toLowerCase().includes(q)
        || String(r.signal_tags ?? '').toLowerCase().includes(q),
      )
    } else {
      list = [...list]
    }
    if (sortKey === 'rank') return sortDesc ? [...list].reverse() : list
    const val = (r: PickItem) => num(r[sortKey])
    return [...list].sort((a, b) => {
      const x = val(a), y = val(b)
      if (x == null && y == null) return a.rank - b.rank
      if (x == null) return 1
      if (y == null) return -1
      return sortDesc ? y - x : x - y
    })
  }, [rawItems, activeSignal, keyword, sortKey, sortDesc])

  const activeMiddleCols = useMemo(
    () => ALL_MIDDLE_COLS.filter(c => visibleCols.has(c.key)),
    [visibleCols],
  )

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
    else { setSortKey(k); setSortDesc(k !== 'rank' && k !== 'rel_ind_open' && k !== 'rel_concept_open') }
  }

  const onScan = () => {
    const today = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(new Date())
    const exists = dates.some(d => d.date === today && d.has_picks)
    if (exists && !window.confirm('今天已经出票。重新扫描会覆盖今天的出票记录和快照，继续？')) return
    scanM.mutate(exists)
  }

  const perf = picks?.perf ?? {}
  const mkt = picks?.market_summary ?? null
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
        ? '09:20 基线 · 09:25:10 自动 · 盘中实时'
        : isLive
          ? '盘中实时追踪'
          : autoEnabled
            ? '09:20 基线 · 09:25:10 自动就绪'
            : '手动扫描模式'

  const recomputedTip = picks?.record_strategy
    ? `当天正式策略为「${picks.record_strategy.name}」，当前按「${picks.strategy?.name ?? ''}」重算`
    : `当天无正式出票记录，当前按「${picks?.strategy?.name ?? ''}」现场重算`

  const officialTip = picks?.picked_at
    ? `当天 ${picks.picked_at.slice(11, 19)} 按「${picks.strategy?.name ?? ''}」正式出票`
    : '按当天正式出票记录展示'

  const renderMiddleCell = (col: ColDef, r: PickItem) => {
    switch (col.key) {
      case 'top_concept': {
        const gn = String(r.top_concept ?? '')
        const indFull = String(r.industry ?? '')
        const indShort = indFull.includes('-') ? indFull.split('-')[0] : indFull
        const gnRel = num(r.concept_rel_open)
        const gnMed = num(r.concept_open_median)
        const gnRed = num(r.concept_red_ratio)
        const gnStrong = num(r.concept_strong_ratio)
        const gnNear = num(r.concept_near_limit_ratio)
        const gnDetails = [
          gnMed != null ? `收缩中位 ${fmtSignedPct(gnMed)}` : '',
          gnRed != null ? `红盘 ${gnRed.toFixed(1)}%` : '',
          gnStrong != null ? `强势 ${gnStrong.toFixed(1)}%` : '',
          gnNear != null && gnNear > 0 ? `近涨停 ${gnNear.toFixed(1)}%` : '',
        ].filter(Boolean).join(' · ')
        const gnTip = [
          gn ? `领涨概念：${gn}${gnRel != null ? `（相对大盘 ${fmtSignedPct(gnRel)}）` : ''}` : '无8~150只细分题材概念',
          gnDetails ? `概念多维：${gnDetails}` : '',
          indFull ? `所属行业：${indFull}` : '',
        ].filter(Boolean).join('\n')
        return (
          <td key={col.key} className="px-2.5 py-2 text-left">
            {gn ? (
              <span className="k-gn-pill font-sans" title={gnTip}>{gn}</span>
            ) : indShort ? (
              <span className="k-ind-pill font-sans" title={gnTip}>{indShort}</span>
            ) : (
              <span className="text-[#7b6e97]">-</span>
            )}
          </td>
        )
      }
      case 'industry': {
        const full = String(r.industry ?? '')
        const short = full.includes('-') ? full.split('-')[0] : full
        return (
          <td key={col.key} className="px-2.5 py-2 text-left">
            {short ? (
              <span className="k-ind-pill font-sans" title={full}>{short}</span>
            ) : (
              <span className="text-[#7b6e97]">-</span>
            )}
          </td>
        )
      }
      case 'alpha_score': {
        const sc = num(r.alpha_score)
        return (
          <td key={col.key} className="px-2.5 py-2 text-right">
            {sc == null ? (
              <span className="text-[#7b6e97]">-</span>
            ) : (
              <span className="inline-flex items-center gap-1.5">
                <span className={`font-bold ${sc >= 65 ? 'text-[#ff8fc6]' : 'text-[#d6c8f2]'}`}>
                  {Math.round(sc)}
                </span>
                <span className="inline-block h-[4px] w-[30px] overflow-hidden rounded-full bg-white/[0.08]">
                  <span
                    className="block h-full rounded-full"
                    style={{
                      width: `${Math.max(8, Math.min(100, sc))}%`,
                      background: 'linear-gradient(90deg, #a855f7, #ff66b2)',
                    }}
                  />
                </span>
              </span>
            )}
          </td>
        )
      }
      case 'auction_price':
        return (
          <td key={col.key} className="px-2.5 py-2 text-right font-medium text-[#e9e0fb]">
            {fmtPrice(num(r.auction_price))}
          </td>
        )
      case 'auction_pct': {
        const pctNum = num(r.auction_pct)
        const pctW = pctNum != null
          ? Math.min(100, Math.max(10, (Math.abs(pctNum) / maxAbsPct) * 100))
          : 0
        return (
          <td key={col.key} className="px-2.5 py-2 text-right">
            <div className="inline-flex min-w-[58px] flex-col items-end gap-[3px]">
              <span className={`font-bold ${priceColorClass(pctNum)}`}>
                {fmtSignedPct(pctNum)}
              </span>
              {pctNum != null && (
                <div className="flex h-[2.5px] w-[46px] justify-end overflow-hidden rounded-full bg-white/[0.06]">
                  <div
                    className="h-full rounded-full opacity-75"
                    style={{ width: `${pctW}%`, background: pctNum >= 0 ? '#ff4d7d' : '#2ee6a8' }}
                  />
                </div>
              )}
            </div>
          </td>
        )
      }
      case 'rel_concept_open': {
        const v = num(r.rel_concept_open)
        return (
          <td key={col.key} className={`px-2.5 py-2 text-right font-medium ${priceColorClass(v)}`}>
            {fmtSignedPct(v)}
          </td>
        )
      }
      case 'rel_ind_open': {
        const v = num(r.rel_ind_open)
        return (
          <td key={col.key} className={`px-2.5 py-2 text-right font-medium ${priceColorClass(v)}`}>
            {fmtSignedPct(v)}
          </td>
        )
      }
      case 'concept_rel_open': {
        const v = num(r.concept_rel_open)
        return (
          <td key={col.key} className={`px-2.5 py-2 text-right ${priceColorClass(v)}`}>
            {fmtSignedPct(v)}
          </td>
        )
      }
      case 'concept_mean_rel_open': {
        const v = num(r.concept_mean_rel_open)
        return (
          <td key={col.key} className={`px-2.5 py-2 text-right ${priceColorClass(v)}`}>
            {fmtSignedPct(v)}
          </td>
        )
      }
      case 'ind_rel_open': {
        const v = num(r.ind_rel_open)
        return (
          <td key={col.key} className={`px-2.5 py-2 text-right ${priceColorClass(v)}`}>
            {fmtSignedPct(v)}
          </td>
        )
      }
      case 'concept_open_median':
      case 'concept_rel_median':
      case 'rel_concept_median':
      case 'ind_open_median':
      case 'ind_rel_median':
      case 'rel_ind_median': {
        const v = num(r[col.key])
        return (
          <td key={col.key} className={`px-2.5 py-2 text-right ${priceColorClass(v)}`}>
            {fmtSignedPct(v)}
          </td>
        )
      }
      case 'concept_red_ratio':
      case 'concept_strong_ratio':
      case 'ind_red_ratio':
      case 'ind_strong_ratio': {
        const v = num(r[col.key])
        return (
          <td key={col.key} className="px-2.5 py-2 text-right">
            {v == null ? '-' : `${v.toFixed(1)}%`}
          </td>
        )
      }
      case 'concept_near_limit_ratio':
      case 'ind_near_limit_ratio': {
        const v = num(r[col.key])
        return (
          <td key={col.key} className={`px-2.5 py-2 text-right font-medium ${v != null && v >= 10 ? 'text-[#ff8fc6]' : ''}`}>
            {v == null ? '-' : `${v.toFixed(1)}%`}
          </td>
        )
      }
      case 'auction_delta_pct': {
        const v = num(r.auction_delta_pct)
        const mult = num(r.auction_amt_mult)
        return (
          <td
            key={col.key}
            className={`px-2.5 py-2 text-right font-medium ${priceColorClass(v)}`}
            title={mult != null ? `9:20→9:25 放量 ${mult.toFixed(2)} 倍` : undefined}
          >
            {fmtSignedPct(v)}
          </td>
        )
      }
      case 'auction_amount':
        return <td key={col.key} className="px-2.5 py-2 text-right">{fmtBigNum(num(r.auction_amount))}</td>
      case 'calc_vol_ratio': {
        const v = num(r.calc_vol_ratio)
        return (
          <td key={col.key} className={`px-2.5 py-2 text-right font-medium ${v != null && v >= 10 ? 'text-[#ff8fc6]' : ''}`}>
            {v == null ? '-' : `${v.toFixed(1)}x`}
          </td>
        )
      }
      case 'prev_pct': {
        const v = num(r.prev_pct)
        const lu = num(r.prev_limit_ups) ?? 0
        return (
          <td key={col.key} className={`px-2.5 py-2 text-right ${priceColorClass(v)}`}>
            <span>{fmtSignedPct(v)}</span>
            {lu > 0 && <span className="k-lu-badge font-sans">{Math.round(lu)}板</span>}
          </td>
        )
      }
      case 'prev_turnover': {
        const v = num(r.prev_turnover)
        return <td key={col.key} className="px-2.5 py-2 text-right">{v == null ? '-' : `${v.toFixed(1)}%`}</td>
      }
      case 'ret_10d':
      case 'ma5_ma20_spread':
      case 'prev_lu_open_prem': {
        const v = num(r[col.key])
        return (
          <td key={col.key} className={`px-2.5 py-2 text-right ${priceColorClass(v)}`}>
            {fmtSignedPct(v)}
          </td>
        )
      }
      case 'touch_lu_10d': {
        const v = num(r.touch_lu_10d)
        return (
          <td key={col.key} className={`px-2.5 py-2 text-right font-medium ${v != null && v >= 1 ? 'text-[#ff8fc6]' : ''}`}>
            {v == null ? '-' : `${Math.round(v)}次`}
          </td>
        )
      }
      case 'mkt_red_ratio': {
        const v = num(r.mkt_red_ratio)
        return <td key={col.key} className="px-2.5 py-2 text-right">{v == null ? '-' : `${v.toFixed(1)}%`}</td>
      }
      case 'auction_yesterday_ratio_pct':
        return <td key={col.key} className="px-2.5 py-2 text-right">{fmtRawPct(r.auction_yesterday_ratio_pct)}</td>
      case 'auction_volume_ratio': {
        const v = num(r.auction_volume_ratio)
        return <td key={col.key} className="px-2.5 py-2 text-right">{v == null ? '-' : v.toFixed(2)}</td>
      }
      case 'auction_turnover_pct':
        return <td key={col.key} className="px-2.5 py-2 text-right">{fmtRawPct(r.auction_turnover_pct)}</td>
      case 'auction_unmatched': {
        const v = num(r.auction_unmatched)
        return <td key={col.key} className={`px-2.5 py-2 text-right ${v == null ? '' : priceColorClass(v)}`}>{fmtBigNum(v)}</td>
      }
      case 'unmatched_amount': {
        const v = num(r.unmatched_amount)
        return <td key={col.key} className={`px-2.5 py-2 text-right ${v == null ? '' : priceColorClass(v)}`}>{fmtBigNum(v)}</td>
      }
      case 'float_market_cap':
        return <td key={col.key} className="px-2.5 py-2 text-right">{fmtBigNum(num(r.float_market_cap))}</td>
    }
  }

  return (
    <div className="relative flex h-full flex-col overflow-y-auto">
      {/* 极光 + 微建筑点阵氛围背景层 */}
      <div className="k-ambient" aria-hidden="true" />

      <div className="relative z-10 mx-auto flex w-full max-w-[1480px] flex-1 flex-col gap-3.5 px-4 py-4 sm:px-6">
        {/* ==================== 1. 顶部命令栏 ==================== */}
        <PageHeader
          icon={<KurumiEmblem className="h-10 w-10" />}
          title="竞价异动"
          tag="KURUMI"
          subtitle="09:20 不可撤单基线 · 09:25:10 终态出票 · 行业+概念双共振与 13 项盘前信号 · T+0 / T+1 收益追踪"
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
                title="按当前策略导出近 1 年的出票与涨跌"
              >
                {csvM.isPending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Download className="h-3.5 w-3.5" />}
                导出 CSV
              </button>
              {SHOW_SHARE_PACKAGE_BTN && (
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
              )}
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
                className="k-select h-8 min-w-[184px] cursor-pointer pl-3 pr-8 text-[12px] font-semibold disabled:cursor-not-allowed disabled:opacity-50"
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
              aria-label="历史回测"
              className={surfaceBtnCls}
              disabled={!metaQ.data || !currentStrategy}
              onClick={() => currentStrategy && setEditing({ strategy: currentStrategy, autoBacktest: true })}
              title="对当前策略运行近 120 / 232 个交易日的 TSP 本地日K回测"
            >
              <BarChart3 className="h-3.5 w-3.5 text-[#ff8fc6]" />
              回测
            </button>
            <button
              type="button"
              aria-label="编辑策略"
              className={surfaceBtnCls}
              disabled={!metaQ.data || !currentStrategy}
              onClick={() => currentStrategy && setEditing({ strategy: currentStrategy })}
            >
              <Pencil className="h-3.5 w-3.5" />
              编辑
            </button>
            <button
              type="button"
              aria-label="新建策略"
              className={surfaceBtnCls}
              disabled={!metaQ.data}
              onClick={() => setEditing({ strategy: emptyStrategy() })}
            >
              <Plus className="h-3.5 w-3.5 text-[#ff8fc6]" />
              新建
            </button>
          </div>
        </section>

        {/* ==================== 2.5 9:25 市场环境 · 领涨行业 · 盘前信号筛选条 ==================== */}
        {(mkt || presentSignals.length > 0) && (
          <section className="k-regime-strip k-anim-2 flex flex-col gap-2.5 px-4 py-3">
            {mkt && (
              <div className="flex flex-wrap items-center justify-between gap-2.5 border-b border-[#e0ceff]/10 pb-2.5">
                <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-[11.5px]">
                  {mkt.red_ratio != null && (
                    <span className="inline-flex items-center gap-1.5">
                      <span className="text-[#7b6e97]">9:25 环境</span>
                      <span className={`font-bold ${
                        mkt.red_ratio >= 55 ? 'text-[#ff4d7d]' : mkt.red_ratio >= 38 ? 'text-[#f7f3ff]' : 'text-[#2ee6a8]'
                      }`}>
                        {mkt.red_ratio >= 55 ? '偏暖' : mkt.red_ratio >= 38 ? '震荡' : '偏冷 · 注意控仓'}
                      </span>
                    </span>
                  )}
                  {mkt.med_pct != null && (
                    <span className="inline-flex items-center gap-1.5">
                      <span className="text-[#7b6e97]">中位</span>
                      <span className={`k-num font-bold ${priceColorClass(mkt.med_pct)}`}>
                        {fmtSignedPct(mkt.med_pct)}
                      </span>
                    </span>
                  )}
                  {mkt.red_ratio != null && (
                    <span className="inline-flex items-center gap-1.5">
                      <span className="text-[#7b6e97]">红盘率</span>
                      <span className="k-num font-semibold text-[#e9e0fb]">{mkt.red_ratio.toFixed(1)}%</span>
                    </span>
                  )}
                  {(mkt.signals['首板弱转强'] ?? 0) > 0 && (
                    <span className="inline-flex items-center gap-1">
                      <span className="text-[#7b6e97]">首板弱转强</span>
                      <span className="k-num font-semibold text-[#ff8fc6]">{mkt.signals['首板弱转强']}只</span>
                    </span>
                  )}
                  {(mkt.signals['断板反包'] ?? 0) > 0 && (
                    <span className="inline-flex items-center gap-1">
                      <span className="text-[#7b6e97]">断板反包</span>
                      <span className="k-num font-semibold text-[#c4b5fd]">{mkt.signals['断板反包']}只</span>
                    </span>
                  )}
                </div>

                {((mkt.top_concepts?.length ?? 0) > 0 || mkt.top_industries.length > 0) && (
                  <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
                    {(mkt.top_concepts?.length ?? 0) > 0 && (
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="text-[11px] text-[#7b6e97]">领涨概念</span>
                        {mkt.top_concepts!.map(gn => {
                          const isOn = keyword.trim() === gn.name
                          const showAvg = gn.raw_avg ?? gn.avg
                          const extra = [
                            gn.median != null ? `收缩中位 ${fmtSignedPct(gn.median)}` : '',
                            gn.red_ratio != null ? `红盘 ${gn.red_ratio.toFixed(1)}%` : '',
                            gn.strong_ratio != null ? `强势 ${gn.strong_ratio.toFixed(1)}% (${gn.strong_n}只)` : `高开≥1.5% 共 ${gn.strong_n} 只`,
                            gn.near_limit_n != null && gn.near_limit_n > 0
                              ? `近涨停 ${gn.near_limit_n} 只 (${(gn.near_limit_ratio ?? 0).toFixed(1)}%)`
                              : '',
                          ].filter(Boolean).join('，')
                          return (
                            <button
                              key={gn.name}
                              type="button"
                              onClick={() => setKeyword(isOn ? '' : gn.name)}
                              title={`${gn.name}（细分题材 ${gn.count} 只，真实均值 ${fmtSignedPct(showAvg)}，${extra}）点击筛选`}
                              className={`k-gn-chip inline-flex cursor-pointer items-center gap-1 px-2.5 py-0.5 text-[11px] ${isOn ? 'is-active' : ''}`}
                            >
                              <span>{gn.name}</span>
                              <span className={`k-num font-bold ${priceColorClass(showAvg)}`}>
                                {fmtSignedPct(showAvg)}
                              </span>
                            </button>
                          )
                        })}
                      </div>
                    )}
                    {mkt.top_industries.length > 0 && (
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="text-[11px] text-[#7b6e97]">领涨行业</span>
                        {mkt.top_industries.map(ind => {
                          const isOn = keyword.trim() === ind.name
                          const showAvg = ind.raw_avg ?? ind.avg
                          const extra = [
                            ind.median != null ? `收缩中位 ${fmtSignedPct(ind.median)}` : '',
                            ind.red_ratio != null ? `红盘 ${ind.red_ratio.toFixed(1)}%` : '',
                            ind.strong_ratio != null ? `强势 ${ind.strong_ratio.toFixed(1)}% (${ind.strong_n}只)` : `高开≥1.5% 共 ${ind.strong_n} 只`,
                            ind.near_limit_n != null && ind.near_limit_n > 0
                              ? `近涨停 ${ind.near_limit_n} 只 (${(ind.near_limit_ratio ?? 0).toFixed(1)}%)`
                              : '',
                          ].filter(Boolean).join('，')
                          return (
                            <button
                              key={ind.full}
                              type="button"
                              onClick={() => setKeyword(isOn ? '' : ind.name)}
                              title={`${ind.full}（成分股 ${ind.count} 只，真实均值 ${fmtSignedPct(showAvg)}，${extra}）点击筛选`}
                              className={`k-ind-chip inline-flex cursor-pointer items-center gap-1 px-2.5 py-0.5 text-[11px] ${isOn ? 'is-active' : ''}`}
                            >
                              <span>{ind.name}</span>
                              <span className={`k-num font-bold ${priceColorClass(showAvg)}`}>
                                {fmtSignedPct(showAvg)}
                              </span>
                            </button>
                          )
                        })}
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}

            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-[11px] font-medium text-[#7b6e97]">信号筛选</span>
              <button
                type="button"
                onClick={() => setActiveSignal(null)}
                className={`k-sig-filter inline-flex items-center gap-1 px-2.5 py-0.5 text-[11px] ${
                  activeSignal === null ? 'is-active' : ''
                }`}
              >
                <span>全部</span>
                <span className="k-num rounded-full bg-white/10 px-1.5 text-[10px] text-[#f7f3ff]">
                  {rawItems.length}
                </span>
              </button>
              {presentSignals.map(lbl => {
                const isRisk = RISK_SIGNALS.has(lbl)
                const isOn = activeSignal === lbl
                return (
                  <button
                    key={lbl}
                    type="button"
                    onClick={() => setActiveSignal(isOn ? null : lbl)}
                    className={`k-sig-filter inline-flex items-center gap-1 px-2.5 py-0.5 text-[11px] ${
                      isRisk ? 'is-risk' : ''
                    } ${isOn ? 'is-active' : ''}`}
                  >
                    {isRisk && <span aria-hidden="true" className="text-[10px] leading-none">⚠</span>}
                    <span>{lbl}</span>
                    <span className="k-num rounded-full bg-white/10 px-1.5 text-[10px]">
                      {localSignalCounts[lbl]}
                    </span>
                  </button>
                )
              })}
              {presentSignals.length === 0 && (
                <span className="text-[11px] text-[#7b6e97]">当前名单暂无特殊信号标签</span>
              )}
            </div>
          </section>
        )}

        {/* ==================== 3. Bento 指标总览 ==================== */}
        <section className="k-anim-2 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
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
                {keyword.trim() || activeSignal ? `${items.length} / ${rawItems.length}` : rawItems.length}
              </span>
              {currentStrategy?.description && (
                <span
                  className="hidden max-w-[340px] truncate text-[11.5px] text-[#7b6e97] xl:inline"
                  title={currentStrategy.description}
                >
                  {currentStrategy.description}
                </span>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-2">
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

              {/* 列显示定制 */}
              <div ref={colMenuRef} className="relative">
                <button
                  type="button"
                  aria-label="列设置"
                  aria-expanded={colMenuOpen}
                  onClick={() => setColMenuOpen(v => !v)}
                  className="k-btn-surface inline-flex h-[30px] items-center gap-1.5 px-2.5 text-[11.5px] font-medium"
                >
                  <Columns3 className="h-3.5 w-3.5 text-[#c4b5fd]" />
                  <span>列设置</span>
                </button>
                {colMenuOpen && (
                  <div className="k-col-popover absolute right-0 top-[calc(100%+6px)] z-30 w-[240px] p-3">
                    <div className="mb-2 flex items-center justify-between border-b border-[#e0ceff]/10 pb-2">
                      <span className="text-[11.5px] font-semibold text-[#f7f3ff]">自定义展示列</span>
                      <button
                        type="button"
                        onClick={resetCols}
                        className="inline-flex items-center gap-1 text-[10.5px] text-[#ff8fc6] hover:underline"
                      >
                        <RotateCcw className="h-3 w-3" /> 恢复默认
                      </button>
                    </div>
                    <div className="grid grid-cols-2 gap-1.5">
                      {ALL_MIDDLE_COLS.map(c => (
                        <label
                          key={c.key}
                          className="inline-flex cursor-pointer items-center gap-1.5 rounded-md px-1.5 py-1 text-[11.5px] text-[#b6a8cf] hover:bg-white/[0.04] hover:text-[#f7f3ff]"
                        >
                          <input
                            type="checkbox"
                            checked={visibleCols.has(c.key)}
                            onChange={() => toggleCol(c.key)}
                          />
                          <span className="truncate">{c.label}</span>
                        </label>
                      ))}
                    </div>
                  </div>
                )}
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
                    placeholder="搜索代码、名称、概念或行业…"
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
                <span>当前筛选条件下没有匹配标的</span>
                <button
                  type="button"
                  className={surfaceBtnCls}
                  onClick={() => { setKeyword(''); setActiveSignal(null) }}
                >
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
                    {activeMiddleCols.map(c => (
                      <th
                        key={c.key}
                        title={c.title}
                        onClick={c.sortKey ? () => onSort(c.sortKey!) : undefined}
                        aria-sort={c.sortKey && sortKey === c.sortKey ? (sortDesc ? 'descending' : 'ascending') : 'none'}
                        className={`px-2.5 py-2.5 transition-colors ${
                          c.align === 'left' ? 'text-left' : 'text-right'
                        } ${c.sortKey ? 'cursor-pointer hover:text-[#f7f3ff]' : ''} ${
                          c.sortKey && sortKey === c.sortKey ? 'text-[#ff8fc6]' : ''
                        }`}
                      >
                        {c.label}{c.sortKey && sortKey === c.sortKey ? (sortDesc ? ' ↓' : ' ↑') : ''}
                      </th>
                    ))}
                    {(
                      [
                        ['t0', 'T+0'],
                        ['t1', 'T+1'],
                        ['total', '总盈亏'],
                      ] as [SortKey, string][]
                    ).map(([key, label]) => (
                      <th
                        key={key}
                        onClick={() => onSort(key)}
                        aria-sort={sortKey === key ? (sortDesc ? 'descending' : 'ascending') : 'none'}
                        className={`k-perf-head cursor-pointer px-3 py-2.5 text-right transition-colors hover:text-[#f7f3ff] ${
                          key === 't0' ? 'k-perf-start' : ''
                        } ${key === 'total' ? 'pr-4' : ''} ${sortKey === key ? 'text-[#ff8fc6]' : ''}`}
                      >
                        {label}{sortKey === key ? (sortDesc ? ' ↓' : ' ↑') : ''}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {items.map((r, rowIdx) => {
                    const tag = boardTag(r.thscode)
                    const sigs = orderedSignals(rowSignals(r))
                    const shownSigs = sigs.slice(0, 3)
                    const extraSigs = sigs.slice(3)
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
                              <span className="text-[10.5px] text-[#7b6e97]">{r.thscode}</span>
                            </div>
                            {shownSigs.length > 0 && (
                              <div className="mt-0.5 flex flex-wrap items-center gap-1 font-sans">
                                {shownSigs.map(s => (
                                  <span key={s.label} className={`k-sig-cap k-sig-${s.tone}`}>
                                    {s.kind === 'risk' && (
                                      <span aria-hidden="true" className="text-[9px] leading-none">⚠</span>
                                    )}
                                    {s.label}
                                  </span>
                                ))}
                                {extraSigs.length > 0 && (
                                  <span
                                    className="k-sig-cap border-[#e0ceff]/15 bg-white/[0.05] text-[#b6a8cf]"
                                    title={sigs.map(s => s.label).join(' · ')}
                                  >
                                    +{extraSigs.length}
                                  </span>
                                )}
                              </div>
                            )}
                          </div>
                        </td>
                        {activeMiddleCols.map(c => renderMiddleCell(c, r))}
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
              相对概念/行业 = 个股竞价涨幅 − 板块截尾均值(±5%) · T+0 = 现价 / 竞价价 − 1 · T+1 = 次日现价 / 昨收 − 1 · 总盈亏 = (1+T+0)×(1+T+1)−1
            </span>
            <span className="hidden sm:inline">点击任意行打开个股详情</span>
          </div>
        </section>
      </div>

      {editing && metaQ.data && (
        <StrategyEditor
          meta={metaQ.data}
          initial={editing.strategy}
          previewDate={activeDate || undefined}
          autoBacktest={editing.autoBacktest}
          onClose={() => setEditing(null)}
          onSaved={s => { setEditing(null); settingsM.mutate({ strategy_id: s.id }) }}
          onDeleted={() => setEditing(null)}
        />
      )}
    </div>
  )
}
