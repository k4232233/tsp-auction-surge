// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import type { Meta, PicksResult, Strategy } from './client'

const mocks = vi.hoisted(() => ({
  meta: vi.fn(),
  strategies: vi.fn(),
  scanStatus: vi.fn(),
  picks: vi.fn(),
  saveSettings: vi.fn(),
  scan: vi.fn(),
  exportCsv: vi.fn(),
  sharePackage: vi.fn(),
  backtest: vi.fn(),
  openStockPreview: vi.fn(),
}))

vi.mock('./client', async importOriginal => {
  const actual = await importOriginal<typeof import('./client')>()
  return {
    ...actual,
    surgeApi: {
      meta: mocks.meta,
      strategies: mocks.strategies,
      scanStatus: mocks.scanStatus,
      picks: mocks.picks,
      saveSettings: mocks.saveSettings,
      scan: mocks.scan,
      exportCsv: mocks.exportCsv,
      sharePackage: mocks.sharePackage,
      backtest: mocks.backtest,
    },
  }
})
vi.mock('./host/bridge', async importOriginal => ({
  ...(await importOriginal<typeof import('./host/bridge')>()),
  openStockPreview: mocks.openStockPreview,
}))

import { AuctionSurgePage, fmtRawPct, fmtRet } from './Page'

const strategy = (id: string, name: string): Strategy => ({
  id, name, description: '', preset: true,
  base: { exclude_st: true, valid_trade: true, float_cap: { enabled: false, min: null, max: null }, exclude_star_bj: true },
  conditions: [], sort: { field: 'auction_pct', desc: true }, limit: null,
})

const meta: Meta = {
  fields: [{ name: 'auction_pct', dtype: 'float', label: '竞价涨幅', unit: '%' }],
  ops: { numeric: ['gte'], string: ['contains'], labels: { gte: '≥', contains: '包含' } },
  settings: { auto_enabled: false, strategy_id: 'preset_standard' },
  fuyao: { available: true, message: 'ok' },
  scheduler_running: true,
}

function picksResult(overrides: Partial<PicksResult> = {}): PicksResult {
  return {
    date: '2026-12-02',
    dates: [
      { date: '2026-12-03', has_snapshot: true, has_picks: true },
      { date: '2026-12-02', has_snapshot: true, has_picks: true },
    ],
    official: true,
    source: 'official',
    record_strategy: { id: 'preset_standard', name: '标准强势异动' },
    picked_at: '2026-12-02T09:25:03+08:00',
    strategy: { id: 'preset_standard', name: '标准强势异动' },
    items: [{
      thscode: '600001.SH', ticker: '600001', name: '测试股份', rank: 1,
      auction_price: 10.3, auction_pct: 3.1, auction_amount: 2e7,
      t0: 0.052, t1: null, total: 0.052,
    }],
    perf: { t0_status: 'frozen', t1_status: 'pending', t1_date: '2026-12-03' },
    stats: { t0: { n: 1, win_rate: 1, avg: 0.052 }, t1: { n: 0, win_rate: null, avg: null }, total: { n: 1, win_rate: 1, avg: 0.052 } },
    snapshot_meta: { timings: { ready_to_pick_ms: 1234 } },
    ...overrides,
  }
}

let container: HTMLDivElement
let root: Root

beforeEach(() => {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  container = document.createElement('div')
  document.body.appendChild(container)
  root = createRoot(container)
  mocks.meta.mockResolvedValue(meta)
  mocks.strategies.mockResolvedValue({
    items: [strategy('preset_standard', '标准强势异动'), strategy('preset_relay', '超强抢筹接力')],
    current: 'preset_standard',
  })
  mocks.scanStatus.mockResolvedValue({ state: 'idle', busy: false })
  mocks.picks.mockResolvedValue(picksResult())
  mocks.saveSettings.mockResolvedValue({ auto_enabled: false, strategy_id: 'preset_relay' })
})

afterEach(() => {
  act(() => root.unmount())
  container.remove()
  vi.clearAllMocks()
})

async function render() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  await act(async () => {
    root.render(<QueryClientProvider client={qc}><AuctionSurgePage /></QueryClientProvider>)
  })
  for (let i = 0; i < 10; i++) await act(async () => { await new Promise(r => setTimeout(r, 0)) })
}

it('keeps small API percent values readable', () => {
  expect(fmtRawPct(0.0013)).toBe('0.0013%')
  expect(fmtRawPct(0.578)).toBe('0.58%')
  expect(fmtRawPct(0)).toBe('0.00%')
  expect(fmtRawPct(null)).toBe('-')
})

it('formats returns with a dash when missing', () => {
  expect(fmtRet(null)).toBe('-')
  expect(fmtRet(0.0523)).toBe('+5.23%')
  expect(fmtRet(-0.01)).toBe('-1.00%')
})

it('renders picks with T+0, dash for pending T+1, and opens stock preview', async () => {
  await render()
  const text = container.textContent ?? ''
  expect(text).toContain('测试股份')
  expect(text).toContain('+5.20%')
  expect(text).toContain('已收盘')
  expect(text).toContain('未到')
  expect(text).not.toContain('分享扩展包')
  const row = container.querySelector('tbody tr') as HTMLTableRowElement
  const cells = Array.from(row.querySelectorAll('td')).map(td => td.textContent)
  expect(cells.slice(-3)).toEqual(['+5.20%', '-', '+5.20%'])
  await act(async () => { row.click() })
  expect(mocks.openStockPreview).toHaveBeenCalledWith(expect.objectContaining({ symbol: '600001.SH' }))
})

it('switching strategy saves it as the pick strategy', async () => {
  await render()
  const select = container.querySelector('select[aria-label="出票策略"]') as HTMLSelectElement
  await act(async () => {
    select.value = 'preset_relay'
    select.dispatchEvent(new Event('change', { bubbles: true }))
  })
  expect(mocks.saveSettings).toHaveBeenCalledWith({ strategy_id: 'preset_relay' })
})

it('uses compact recomputed badge instead of banner when switching strategy', async () => {
  mocks.picks.mockResolvedValue(picksResult({
    official: false, source: 'recomputed',
    strategy: { id: 'preset_relay', name: '超强抢筹接力' },
  }))
  await render()
  expect(container.textContent).not.toContain('当天正式出票策略是「标准强势异动」')
  expect(container.textContent).toContain('快照重算')
  const badge = Array.from(container.querySelectorAll('span')).find(s => s.textContent === '快照重算')
  expect(badge?.getAttribute('title')).toContain('标准强势异动')
})

it('opens calendar picker, disables dates without snapshot, and selects available snapshot dates', async () => {
  await render()
  const trigger = container.querySelector('button[aria-label="选择日期"]') as HTMLButtonElement
  expect(trigger.textContent).toContain('2026-12-02')
  await act(async () => { trigger.click() })

  const dialog = container.querySelector('[role="dialog"][aria-label="选择交易日"]')
  expect(dialog).not.toBeNull()
  expect(dialog?.textContent).toContain('2026年12月')
  expect(dialog?.textContent).toContain('灰色为无快照或非交易日，不可选')

  const disabledDay = dialog?.querySelector('button[aria-label="2026-12-01"]') as HTMLButtonElement
  const enabledDay = dialog?.querySelector('button[aria-label="2026-12-03"]') as HTMLButtonElement
  expect(disabledDay.disabled).toBe(true)
  expect(enabledDay.disabled).toBe(false)

  await act(async () => { enabledDay.click() })
  expect(mocks.picks).toHaveBeenCalledWith('2026-12-03', 'preset_standard')
  expect(container.querySelector('[role="dialog"][aria-label="选择交易日"]')).toBeNull()
})

it('warns when the official picks were made with failed batches', async () => {
  mocks.picks.mockResolvedValue(picksResult({
    partial: true, snapshot_meta: { counts: { failed_batches: 2 } },
  }))
  await render()
  expect(container.textContent).toContain('有 2 批数据拉取失败，名单可能不全')
})

it('shows empty state before any snapshot', async () => {
  mocks.picks.mockResolvedValue(picksResult({ date: null, dates: [], items: [] }))
  await render()
  expect(container.textContent).toContain('还没有竞价快照')
})

it('filters visible picks by keyword and supports quick sort chips', async () => {
  mocks.picks.mockResolvedValue(picksResult({
    items: [
      {
        thscode: '600001.SH', ticker: '600001', name: '测试股份', rank: 1,
        auction_price: 10.3, auction_pct: 3.1, auction_amount: 2e7,
        t0: 0.02, t1: null, total: 0.02,
      },
      {
        thscode: '300750.SZ', ticker: '300750', name: '宁德示例', rank: 2,
        auction_price: 180.0, auction_pct: 6.5, auction_amount: 8e7,
        t0: 0.08, t1: null, total: 0.08,
      },
    ],
  }))
  await render()

  // 点击“竞价涨幅”快捷排序胶囊，涨幅高的排前面
  const pctChip = Array.from(container.querySelectorAll('button')).find(b => b.textContent?.includes('竞价涨幅')) as HTMLButtonElement
  await act(async () => { pctChip.click() })
  const rowsAfterSort = Array.from(container.querySelectorAll('tbody tr'))
  expect(rowsAfterSort).toHaveLength(2)
  expect(rowsAfterSort[0].textContent).toContain('宁德示例')

  // 输入关键字过滤标的
  const input = container.querySelector('input[aria-label="筛选标的"]') as HTMLInputElement
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set
  await act(async () => {
    setter?.call(input, '300750')
    input.dispatchEvent(new Event('input', { bubbles: true }))
  })
  const rowsAfterFilter = Array.from(container.querySelectorAll('tbody tr'))
  expect(rowsAfterFilter).toHaveLength(1)
  expect(rowsAfterFilter[0].textContent).toContain('宁德示例')
})

it('renders market regime, multi-signal filter pills, column customizer, and backtest modal', async () => {
  mocks.backtest.mockResolvedValue({
    date_range: ['2025-12-22', '2026-12-07'],
    total_days: 232,
    skipped_fields: [],
    d120: { days: 120, picks: 800, per_day: 6.7, t0: 0.31, t0_win: 52.1, t0_ex: 0.36, day_ex_win: 61.7, t1: -0.21, t1_win: 46.6, tot: 0.09, tot_win: 49.6, tot_ex: 0.19, max_t1_1pct: 63.3 },
    d232: { days: 231, picks: 1595, per_day: 6.9, t0: 0.39, t0_win: 52.7, t0_ex: 0.38, day_ex_win: 59.3, t1: -0.07, t1_win: 47.5, tot: 0.32, tot_win: 50.3, tot_ex: 0.3, max_t1_1pct: 63.4 },
    is: { days: 116, picks: 835, per_day: 7.2, t0: 0.46, t0_win: 53.3, t0_ex: 0.4, day_ex_win: 56.9, t1: 0.06, t1_win: 48.3, tot: 0.52, tot_win: 51.0, tot_ex: 0.41, max_t1_1pct: 63.5 },
    oos: { days: 115, picks: 760, per_day: 6.6, t0: 0.31, t0_win: 52.1, t0_ex: 0.36, day_ex_win: 61.7, t1: -0.21, t1_win: 46.6, tot: 0.09, tot_win: 49.6, tot_ex: 0.19, max_t1_1pct: 63.3 },
  })
  mocks.picks.mockResolvedValue(picksResult({
    market_summary: {
      med_pct: -0.15, avg_pct: 0.1, red_ratio: 58.2, total_stocks: 4400,
      top_industries: [{ name: '半导体', full: '半导体-芯片', avg: 1.45, raw_avg: 1.85, median: 1.1, red_ratio: 72.5, rel: 1.35, strong_n: 8, strong_ratio: 20.0, near_limit_n: 2, near_limit_ratio: 5.0, count: 40 }],
      top_concepts: [{ name: '光刻机', avg: 1.82, raw_avg: 2.65, median: 1.4, red_ratio: 82.1, rel: 1.72, strong_n: 6, strong_ratio: 21.4, near_limit_n: 3, near_limit_ratio: 10.7, count: 28 }],
      signals: { 首板弱转强: 3, 断板反包: 2 },
      has_kline: true, has_industry: true, has_concept: true, has_920: true,
    },
    items: [
      {
        thscode: '600001.SH', ticker: '600001', name: '强势甲', rank: 1,
        industry: '半导体-芯片', top_concept: '光刻机', alpha_score: 82, auction_price: 10.3, auction_pct: 2.5,
        rel_concept_open: -1.3, rel_ind_open: -1.1, auction_delta_pct: 1.4, auction_amount: 2e7, calc_vol_ratio: 3.2,
        prev_pct: 10.0, prev_limit_ups: 1, prev_turnover: 4.5,
        signals: [
          { label: '首板弱转强', kind: 'opp', tone: 'pink' },
          { label: '竞价弱转强', kind: 'opp', tone: 'cyan' },
        ],
        t0: 0.052, t1: null, total: 0.052,
      },
      {
        thscode: '600002.SH', ticker: '600002', name: '普通乙', rank: 2,
        industry: '银行', top_concept: '', alpha_score: 55, auction_price: 8.0, auction_pct: -0.5,
        rel_ind_open: 0.1, auction_amount: 5e6, calc_vol_ratio: 1.1,
        signals: [],
        t0: -0.01, t1: null, total: -0.01,
      },
    ],
  }))
  await render()
  expect(container.textContent).toContain('偏暖')
  expect(container.textContent).toContain('光刻机')
  expect(container.textContent).toContain('半导体')
  expect(container.textContent).toContain('首板弱转强')
  expect(container.textContent).toContain('竞价弱转强')

  // 点击信号筛选只保留命中「首板弱转强」的标的
  const sigBtn = Array.from(container.querySelectorAll('button')).find(b => b.textContent?.includes('首板弱转强')) as HTMLButtonElement
  await act(async () => { sigBtn.click() })
  expect(container.querySelectorAll('tbody tr')).toHaveLength(1)
  expect(container.querySelector('tbody tr')?.textContent).toContain('强势甲')

  // 默认列包含「未匹配额」, 默认隐藏「相对行业」「昨换手」及 V2 可选列
  const headers = Array.from(container.querySelectorAll('thead th')).map(th => th.textContent?.trim() ?? '')
  expect(headers).toContain('未匹配额')
  expect(headers).not.toContain('相对行业')
  expect(headers).not.toContain('昨换手')
  expect(headers).not.toContain('概念收缩中位')
  expect(container.textContent).toContain('+2.65%') // 领涨概念芯片优先显示真实均值 raw_avg

  // 打开列设置并确认包含 V2 可选列
  const colBtn = container.querySelector('button[aria-label="列设置"]') as HTMLButtonElement
  await act(async () => { colBtn.click() })
  expect(container.textContent).toContain('自定义展示列')
  expect(container.textContent).toContain('概念收缩中位')
  expect(container.textContent).toContain('概念中位强弱')
  expect(container.textContent).toContain('相对概念中位')
  expect(container.textContent).toContain('概念涨停共振')
  expect(container.textContent).toContain('10日触板')
  expect(container.textContent).toContain('大盘红盘率')
  expect(container.textContent).toContain('昨板今溢价')

  // 点击回测按钮自动触发历史回测并展示结果
  const btBtn = container.querySelector('button[aria-label="历史回测"]') as HTMLButtonElement
  await act(async () => { btBtn.click() })
  for (let i = 0; i < 6; i++) await act(async () => { await new Promise(r => setTimeout(r, 0)) })
  expect(mocks.backtest).toHaveBeenCalled()
  expect(container.textContent).toContain('63.4%')
})
