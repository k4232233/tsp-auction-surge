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
