import { extensionRequest } from './host/bridge'

/** 与 extension.yaml、后端 EXTENSION_ID 一致 */
export const EXTENSION_ID = 'custom.auction_surge'

export type NumericOp = 'gt' | 'gte' | 'lt' | 'lte' | 'eq' | 'ne' | 'between'
export type StringOp =
  | 'eq'
  | 'ne'
  | 'contains'
  | 'contains_any'
  | 'not_contains'
  | 'startswith'
  | 'not_startswith'

export interface FieldMeta {
  name: string
  dtype: 'float' | 'string'
  label: string
  /** 存储 / 接口单位 */
  unit: string
  /** 策略编辑输入单位 (如金额按万元输入) */
  input_unit?: string
  /** 输入值 × input_scale = 存储值 */
  input_scale?: number
}

export interface Condition {
  field: string
  op: NumericOp | StringOp
  /** 数值条件编辑中可暂存为文本, 由后端统一校验 */
  value: number | string
  value2?: number | string
}

export interface StrategyBase {
  exclude_st: boolean
  valid_trade: boolean
  float_cap: { enabled: boolean; min: number | null; max: number | null }
  exclude_star_bj: boolean
}

export interface Strategy {
  id: string
  name: string
  description: string
  preset: boolean
  base: StrategyBase
  conditions: Condition[]
  sort: { field: string; desc: boolean }
  limit: number | null
}

export interface Settings {
  auto_enabled: boolean
  strategy_id: string
}

export interface Meta {
  fields: FieldMeta[]
  ops: { numeric: NumericOp[]; string: StringOp[]; labels: Record<string, string> }
  settings: Settings
  fuyao: { available: boolean; message: string }
  scheduler_running: boolean
}

export interface SignalBadge {
  label: string
  kind: 'opp' | 'risk'
  tone: 'pink' | 'violet' | 'cyan' | 'mint' | 'warn' | 'danger'
}

export interface PickItem {
  thscode: string
  ticker: string
  name: string
  rank: number
  t0: number | null
  t1: number | null
  total: number | null
  signals?: SignalBadge[]
  [field: string]: unknown
}

export interface Stat {
  n: number
  win_rate: number | null
  avg: number | null
}

export type PerfStatus = 'frozen' | 'live' | 'kline' | 'pending' | 'missing' | 'error' | 'empty'

export interface DateEntry {
  date: string
  has_snapshot: boolean
  has_picks: boolean
}

export interface TopIndustry {
  name: string
  full: string
  avg: number
  raw_avg?: number
  median?: number
  med_raw?: number
  rel: number
  red_ratio?: number
  strong_n: number
  strong_ratio?: number
  near_limit_n?: number
  near_limit_ratio?: number
  heat?: number
  count: number
}

export interface TopConcept {
  name: string
  avg: number
  raw_avg?: number
  median?: number
  med_raw?: number
  rel: number
  red_ratio?: number
  strong_n: number
  strong_ratio?: number
  near_limit_n?: number
  near_limit_ratio?: number
  heat?: number
  count: number
}

export interface MarketSummary {
  med_pct: number | null
  avg_pct: number | null
  red_ratio: number | null
  strong_ratio?: number | null
  prev_lu_open_prem?: number | null
  total_stocks: number
  top_industries: TopIndustry[]
  top_concepts?: TopConcept[]
  signals: Record<string, number>
  has_kline: boolean
  has_industry: boolean
  has_concept?: boolean
  has_920: boolean
}

export interface PicksResult {
  date: string | null
  dates: DateEntry[]
  official: boolean
  source: 'official' | 'recomputed' | 'no_snapshot' | 'none'
  record_strategy: { id: string; name: string } | null
  picked_at: string | null
  /** 出票时有批次拉取失败, 名单可能不全 */
  partial?: boolean
  strategy: { id: string; name: string } | null
  items: PickItem[]
  perf: { t0_status?: PerfStatus; t1_status?: PerfStatus; t1_date?: string | null }
  stats: { t0?: Stat; t1?: Stat; total?: Stat }
  market_summary?: MarketSummary | null
  snapshot_meta: {
    collected_at?: string
    counts?: Record<string, number>
    timings?: Record<string, number>
    has_920_baseline?: boolean
  } | null
}

export interface ScanStatus {
  state: 'idle' | 'running' | 'waiting' | 'done' | 'partial' | 'error' | 'skipped'
  busy: boolean
  trigger?: string
  date?: string | null
  message?: string
  started_at?: string
  finished_at?: string | null
  picked_at?: string
  timings?: Record<string, number>
  counts?: Record<string, number>
  errors?: string[]
}

export interface PreviewResult {
  date: string | null
  count: number
  items: PickItem[]
}

export interface BacktestStats {
  days: number
  picks: number
  per_day: number
  t0: number | null
  t0_win: number | null
  t0_ex: number | null
  day_ex_win: number | null
  t1: number | null
  t1_win: number | null
  tot: number | null
  tot_win: number | null
  tot_ex: number | null
  max_t1_1pct: number | null
}

export interface BacktestResult {
  date_range: [string, string]
  total_days: number
  skipped_fields: string[]
  d120: BacktestStats
  d232: BacktestStats
  is: BacktestStats
  oos: BacktestStats
}

export const surgeKeys = {
  all: ['custom', 'auction-surge'] as const,
  meta: () => ['custom', 'auction-surge', 'meta'] as const,
  strategies: () => ['custom', 'auction-surge', 'strategies'] as const,
  status: () => ['custom', 'auction-surge', 'scan-status'] as const,
  picks: (date: string, strategyId: string) =>
    ['custom', 'auction-surge', 'picks', date || 'latest', strategyId] as const,
}

/**
 * 经宿主 ctx.api.extensionRequest 调用本扩展接口 (同源、自带登录态、统一错误解析)。
 * quiet: 错误由页面自己展示, 不再弹宿主 toast。
 */
function request<T>(path: string, init?: { method?: string; body?: unknown; timeoutMs?: number }): Promise<T> {
  return extensionRequest<T>(EXTENSION_ID, path, {
    method: init?.method ?? 'GET',
    body: init?.body === undefined ? undefined : JSON.stringify(init.body),
    quiet: true,
    timeoutMs: init?.timeoutMs ?? 30_000,
  })
}

function query(params: Record<string, string | boolean | undefined>): string {
  const q = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== '' && v !== false) q.set(k, String(v))
  }
  const s = q.toString()
  return s ? `?${s}` : ''
}

export const surgeApi = {
  meta: () => request<Meta>('/meta'),
  saveSettings: (patch: Partial<Settings>) =>
    request<Settings>('/settings', { method: 'PUT', body: patch }),
  strategies: () => request<{ items: Strategy[]; current: string }>('/strategies'),
  createStrategy: (s: Omit<Strategy, 'id' | 'preset'> & { id?: string }) =>
    request<Strategy>('/strategies', { method: 'POST', body: s }),
  updateStrategy: (s: Strategy) =>
    request<Strategy>(`/strategies/${encodeURIComponent(s.id)}`, { method: 'PUT', body: s }),
  deleteStrategy: (id: string) =>
    request<{ ok: boolean }>(`/strategies/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  resetStrategy: (id: string) =>
    request<Strategy>(`/strategies/${encodeURIComponent(id)}/reset`, { method: 'POST' }),
  preview: (strategy: Strategy, date?: string) =>
    request<PreviewResult>('/strategies/preview', { method: 'POST', body: { strategy, date: date || null } }),
  backtest: (strategy: Strategy, days = 232) =>
    request<BacktestResult>('/strategies/backtest', { method: 'POST', body: { strategy, days }, timeoutMs: 60_000 }),
  picks: (date: string, strategyId: string) =>
    request<PicksResult>(`/picks${query({ date, strategy_id: strategyId })}`),
  scanStatus: () => request<ScanStatus>('/scan/status'),
  scan: (force: boolean) => request<{ accepted: boolean }>('/scan', { method: 'POST', body: { force } }),
  exportCsv: (params: { start?: string; end?: string; strategyId?: string }) =>
    download(
      `/export.csv${query({ start: params.start, end: params.end, strategy_id: params.strategyId })}`,
      `竞价异动-${params.start || 'all'}-${params.end || 'latest'}.csv`,
    ),
  sharePackage: () => download('/share/package', `竞价异动扩展包-${new Date().toISOString().slice(0, 10)}.zip`, 120_000),
}

/** 下载文件; 失败时宿主请求封装抛出后端给出的原因, 不会把错误 JSON 当文件保存。 */
async function download(path: string, filename: string, timeoutMs = 60_000): Promise<void> {
  const blob = await extensionRequest<Blob>(EXTENSION_ID, path, {
    quiet: true, timeoutMs, responseType: 'blob',
  })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1_000)
}
