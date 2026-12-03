// 与 TSP frontend/src/lib/format.ts、components/stock-table/primitives.tsx 同口径的最小副本
// (页面包不能 import 宿主模块)。宿主改了展示口径时同步这里。

export function fmtPrice(v: number | null | undefined, digits = 2): string {
  if (v == null || Number.isNaN(v)) return '—'
  return v.toFixed(digits)
}

/** A 股语义色: 红涨绿跌, 仅用于价格相关元素 */
export function priceColorClass(v: number | null | undefined): string {
  if (v == null || Number.isNaN(v) || v === 0) return 'text-muted'
  return v > 0 ? 'text-bull' : 'text-bear'
}

export function fmtBigNum(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return '—'
  const sign = v < 0 ? '-' : ''
  const a = Math.abs(v)
  if (a >= 1_000_000_000_000) return `${sign}${(a / 1_000_000_000_000).toFixed(2)}万亿`
  if (a >= 100_000_000) return `${sign}${(a / 100_000_000).toFixed(2)}亿`
  if (a >= 10_000) return `${sign}${(a / 10_000).toFixed(0)}万`
  return v.toFixed(0)
}

export function boardTag(symbol: string): { label: string; color: string } | null {
  if (/^(300|301)/.test(symbol)) return { label: '创', color: 'text-[#f97316] bg-[#f97316]/12 border-[#f97316]/25' }
  if (/^688/.test(symbol)) return { label: '科', color: 'text-cyan-400 bg-cyan-400/12 border-cyan-400/25' }
  if (/\.BJ$/.test(symbol)) return { label: '北', color: 'text-purple-400 bg-purple-400/12 border-purple-400/25' }
  return null
}
