import { useEffect, useMemo, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { BarChart3, Copy, Eye, Loader2, Plus, RotateCcw, Save, Trash2, X } from 'lucide-react'
import { Modal } from './host/Modal'
import {
  surgeApi, surgeKeys,
  type BacktestResult, type BacktestStats, type Condition, type FieldMeta, type Meta,
  type NumericOp, type Strategy, type StringOp,
} from './client'

const YI = 100_000_000

const inputCls =
  'k-input h-[34px] px-2.5 text-[12px] disabled:cursor-not-allowed disabled:opacity-45'
const selectCls =
  'k-select h-[34px] px-2.5 text-[12px] disabled:cursor-not-allowed disabled:opacity-45'
const surfaceBtnCls =
  'k-btn-surface inline-flex h-8 items-center justify-center gap-1.5 px-3 text-[12px] font-medium disabled:cursor-not-allowed disabled:opacity-40'

function numOrNull(v: string): number | null {
  if (v.trim() === '') return null
  const n = Number(v)
  return Number.isFinite(n) ? n : null
}

function inputUnit(f: FieldMeta): string {
  return f.input_unit ?? f.unit
}

function fieldLabel(f: FieldMeta): string {
  const u = inputUnit(f)
  return u ? `${f.label}(${u})` : f.label
}

/** 存储值 (元) 与编辑值 (万元) 互转; 只处理数值条件, 文本与不缩放字段原样返回 */
function scaleValue(v: number | string | undefined, scale: number, toStorage: boolean) {
  if (v === undefined || scale === 1) return v
  const n = typeof v === 'number' ? v : (typeof v === 'string' && v.trim() !== '' ? Number(v) : NaN)
  if (!Number.isFinite(n)) return v // 非法输入原样交给后端校验报错
  // toPrecision 消除 0.1 × 10000 这类二进制尾差
  return Number((toStorage ? n * scale : n / scale).toPrecision(12))
}

export function convertConditions(s: Strategy, fields: FieldMeta[], toStorage: boolean): Strategy {
  const scales = new Map(fields.map(f => [f.name, f.input_scale ?? 1]))
  return {
    ...s,
    conditions: s.conditions.map(c => {
      const scale = scales.get(c.field) ?? 1
      if (scale === 1) return c
      const out: Condition = { ...c, value: scaleValue(c.value, scale, toStorage) as number | string }
      if (c.value2 !== undefined) out.value2 = scaleValue(c.value2, scale, toStorage)
      return out
    }),
  }
}

export function emptyStrategy(): Strategy {
  return {
    id: '',
    name: '新策略',
    description: '',
    preset: false,
    base: {
      exclude_st: true,
      valid_trade: true,
      float_cap: { enabled: false, min: null, max: null },
      exclude_star_bj: false,
    },
    conditions: [{ field: 'auction_pct', op: 'between', value: 2, value2: 7.5 }],
    sort: { field: 'auction_pct', desc: true },
    limit: null,
  }
}

interface Props {
  meta: Meta
  initial: Strategy
  /** 预览命中数用的快照日期 (当前查看日) */
  previewDate?: string
  /** 打开后立即执行历史回测 */
  autoBacktest?: boolean
  onClose: () => void
  onSaved: (s: Strategy) => void
  onDeleted: (id: string) => void
}

function fmtBtPct(v: number | null): string {
  if (v == null || !Number.isFinite(v)) return '-'
  return `${v > 0 ? '+' : ''}${v.toFixed(2)}%`
}

function btCls(v: number | null): string {
  if (v == null || v === 0) return 'text-[#7b6e97]'
  return v > 0 ? 'text-[#ff4d7d]' : 'text-[#2ee6a8]'
}

export function StrategyEditor({
  meta, initial, previewDate, autoBacktest, onClose, onSaved, onDeleted,
}: Props) {
  const qc = useQueryClient()
  // 编辑态按输入单位 (万元) 展示, 提交时换回存储单位 (元)
  const toEdit = (s: Strategy) => convertConditions(structuredClone(s), meta.fields, false)
  const [draft, setDraft] = useState<Strategy>(() => toEdit(initial))
  const stored = () => convertConditions(draft, meta.fields, true)
  const [error, setError] = useState<string | null>(null)
  const [preview, setPreview] = useState<string | null>(null)
  const [btResult, setBtResult] = useState<BacktestResult | null>(null)
  const [btWin, setBtWin] = useState<'d120' | 'd232'>('d232')
  const isNew = !initial.id
  const fields = meta.fields
  const byName = useMemo(() => new Map(fields.map(f => [f.name, f])), [fields])
  const numericFields = fields.filter(f => f.dtype === 'float')
  const opLabel = (op: string) => meta.ops.labels[op] ?? op

  const invalidate = () => qc.invalidateQueries({ queryKey: surgeKeys.all })
  const fail = (e: Error) => setError(e.message || '保存失败')

  const save = useMutation({
    mutationFn: () => (isNew
      ? surgeApi.createStrategy({ ...stored(), id: undefined })
      : surgeApi.updateStrategy(stored())),
    onSuccess: s => { void invalidate(); onSaved(s) },
    onError: fail,
  })
  const saveAs = useMutation({
    mutationFn: () => surgeApi.createStrategy({ ...stored(), id: undefined, name: `${draft.name} 副本` }),
    onSuccess: s => { void invalidate(); onSaved(s) },
    onError: fail,
  })
  const reset = useMutation({
    mutationFn: () => surgeApi.resetStrategy(draft.id),
    onSuccess: s => { setDraft(toEdit(s)); setBtResult(null); void invalidate() },
    onError: fail,
  })
  const remove = useMutation({
    mutationFn: () => surgeApi.deleteStrategy(draft.id),
    onSuccess: () => { void invalidate(); onDeleted(draft.id) },
    onError: fail,
  })
  const runPreview = useMutation({
    mutationFn: () => surgeApi.preview({ ...stored(), id: draft.id || 'draft' }, previewDate),
    onSuccess: r => {
      setError(null)
      setPreview(r.date ? `${r.date} 快照命中 ${r.count} 只` : '暂无快照可预览')
    },
    onError: fail,
  })
  const runBacktest = useMutation({
    mutationFn: () => surgeApi.backtest({ ...stored(), id: draft.id || 'draft' }, 232),
    onSuccess: r => {
      setError(null)
      setBtResult(r)
    },
    onError: fail,
  })
  useEffect(() => {
    if (autoBacktest) runBacktest.mutate()
    // 仅在打开时按需自动跑一次回测
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [autoBacktest])
  const busy = save.isPending || saveAs.isPending || reset.isPending || remove.isPending

  const patch = (p: Partial<Strategy>) => setDraft(d => ({ ...d, ...p }))
  const patchBase = (p: Partial<Strategy['base']>) => setDraft(d => ({ ...d, base: { ...d.base, ...p } }))
  const setCond = (i: number, c: Condition) =>
    setDraft(d => ({ ...d, conditions: d.conditions.map((x, j) => (j === i ? c : x)) }))

  const changeField = (i: number, field: string) => {
    const dtype = byName.get(field)?.dtype
    setCond(i, dtype === 'string'
      ? { field, op: 'not_contains', value: '' }
      : { field, op: 'gte', value: 0 })
  }

  const cap = draft.base.float_cap

  return (
    <Modal
      onClose={onClose}
      labelledBy="auction-surge-editor-title"
      overlayClassName="fixed inset-0 z-50 flex items-center justify-center bg-[#06030e]/75 p-4 backdrop-blur-md"
      panelClassName="k-modal flex w-[94vw] max-w-[720px] max-h-[88vh] flex-col overflow-hidden"
    >
      {/* 弹窗头部 */}
      <div className="flex items-center justify-between border-b border-[#e0ceff]/10 px-5 py-3.5">
        <div className="flex items-center gap-2.5">
          <span className="k-accent-orb" />
          <h2 id="auction-surge-editor-title" className="text-[15px] font-bold text-[#f7f3ff]">
            {isNew ? '新建策略' : `编辑策略 · ${initial.name}`}
          </h2>
          {draft.preset && !isNew && (
            <span className="k-badge px-2 py-0.5 text-[10px] font-bold">预设</span>
          )}
        </div>
        <button
          type="button"
          aria-label="关闭"
          onClick={onClose}
          className="k-cal-nav flex h-7 w-7 items-center justify-center"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      </div>

      {/* 弹窗主体 */}
      <div className="flex-1 space-y-3.5 overflow-y-auto px-5 py-4 text-[12px] text-[#b6a8cf]">
        <div className="grid gap-3 sm:grid-cols-[1fr_1.8fr]">
          <label className="flex flex-col gap-1.5">
            <span className="text-[11px] font-medium text-[#7b6e97]">策略名称</span>
            <input className={inputCls} value={draft.name} maxLength={40}
              onChange={e => patch({ name: e.target.value })} />
          </label>
          <label className="flex flex-col gap-1.5">
            <span className="text-[11px] font-medium text-[#7b6e97]">策略说明</span>
            <input className={inputCls} value={draft.description} maxLength={300} placeholder="可选：描述该策略的选股逻辑"
              onChange={e => patch({ description: e.target.value })} />
          </label>
        </div>

        {/* 基础过滤 */}
        <fieldset className="k-sub-card p-3.5">
          <legend className="px-1 text-[11.5px] font-semibold tracking-[0.02em] text-[#ff8fc6]">基础过滤</legend>
          <div className="mt-1 flex flex-wrap items-center gap-2">
            <label className={`k-pill-check inline-flex cursor-pointer items-center gap-1.5 px-2.5 py-1.5 text-[12px] ${draft.base.exclude_st ? 'is-on' : ''}`}>
              <input type="checkbox" checked={draft.base.exclude_st}
                onChange={e => patchBase({ exclude_st: e.target.checked })} />
              剔除 ST / *ST
            </label>
            <label className={`k-pill-check inline-flex cursor-pointer items-center gap-1.5 px-2.5 py-1.5 text-[12px] ${draft.base.valid_trade ? 'is-on' : ''}`}>
              <input type="checkbox" checked={draft.base.valid_trade}
                onChange={e => patchBase({ valid_trade: e.target.checked })} />
              剔除停牌 / 零成交
            </label>
            <label className={`k-pill-check inline-flex cursor-pointer items-center gap-1.5 px-2.5 py-1.5 text-[12px] ${draft.base.exclude_star_bj ? 'is-on' : ''}`}>
              <input type="checkbox" checked={draft.base.exclude_star_bj}
                onChange={e => patchBase({ exclude_star_bj: e.target.checked })} />
              剔除双创板 / 北交所
            </label>
            <div className={`k-pill-check inline-flex flex-wrap items-center gap-1.5 px-2.5 py-1 text-[12px] ${cap.enabled ? 'is-on' : ''}`}>
              <label className="inline-flex cursor-pointer items-center gap-1.5">
                <input type="checkbox" checked={cap.enabled}
                  onChange={e => patchBase({ float_cap: { ...cap, enabled: e.target.checked } })} />
                流通市值
              </label>
              <input aria-label="流通市值下限(亿)" className="k-input k-num h-6 w-14 px-1.5 text-[11.5px] disabled:opacity-45" disabled={!cap.enabled}
                placeholder="下限"
                value={cap.min == null ? '' : String(cap.min / YI)}
                onChange={e => {
                  const v = numOrNull(e.target.value)
                  patchBase({ float_cap: { ...cap, min: v == null ? null : v * YI } })
                }} />
              <span className="text-[#7b6e97]">~</span>
              <input aria-label="流通市值上限(亿)" className="k-input k-num h-6 w-14 px-1.5 text-[11.5px] disabled:opacity-45" disabled={!cap.enabled}
                placeholder="上限"
                value={cap.max == null ? '' : String(cap.max / YI)}
                onChange={e => {
                  const v = numOrNull(e.target.value)
                  patchBase({ float_cap: { ...cap, max: v == null ? null : v * YI } })
                }} />
              <span className="text-[11px] text-[#7b6e97]">亿</span>
            </div>
          </div>
        </fieldset>

        {/* 筛选条件 */}
        <fieldset className="k-sub-card p-3.5">
          <legend className="px-1 text-[11.5px] font-semibold tracking-[0.02em] text-[#ff8fc6]">条件（全部满足）</legend>
          <div className="mt-1 space-y-2">
            {draft.conditions.map((c, i) => {
              const f = byName.get(c.field)
              const isStr = f?.dtype === 'string'
              const ops = isStr ? meta.ops.string : meta.ops.numeric
              return (
                <div key={i} className="flex flex-wrap items-center gap-2 rounded-[10px] border border-[#e0ceff]/10 bg-white/[0.025] px-2.5 py-2">
                  <span className="k-num w-5 text-[11px] font-semibold text-[#7b6e97]">{i + 1}.</span>
                  <select aria-label={`条件${i + 1}字段`} className={`${selectCls} h-[30px]`} value={c.field}
                    onChange={e => changeField(i, e.target.value)}>
                    {fields.map(x => <option key={x.name} value={x.name}>{fieldLabel(x)}</option>)}
                  </select>
                  <select aria-label={`条件${i + 1}运算符`} className={`${selectCls} h-[30px]`} value={c.op}
                    onChange={e => {
                      const op = e.target.value as NumericOp | StringOp
                      setCond(i, op === 'between'
                        ? { ...c, op, value2: c.value2 ?? c.value }
                        : { field: c.field, op, value: c.value })
                    }}>
                    {ops.map(op => <option key={op} value={op}>{opLabel(op)}</option>)}
                  </select>
                  {isStr ? (
                    <input aria-label={`条件${i + 1}值`} className="k-input h-[30px] w-28 px-2.5 text-[12px]" value={String(c.value)}
                      maxLength={40} onChange={e => setCond(i, { ...c, value: e.target.value })} />
                  ) : (
                    <input aria-label={`条件${i + 1}值`} type="number" step="any" className="k-input k-num h-[30px] w-24 px-2.5 text-[12px]"
                      value={String(c.value)}
                      onChange={e => setCond(i, { ...c, value: e.target.value })} />
                  )}
                  {c.op === 'between' && (
                    <>
                      <span className="text-[#7b6e97]">~</span>
                      <input aria-label={`条件${i + 1}上限`} type="number" step="any" className="k-input k-num h-[30px] w-24 px-2.5 text-[12px]"
                        value={String(c.value2 ?? '')}
                        onChange={e => setCond(i, { ...c, value2: e.target.value })} />
                    </>
                  )}
                  {f && inputUnit(f) && <span className="text-[11px] text-[#7b6e97]">{inputUnit(f)}</span>}
                  <button type="button" aria-label={`删除条件${i + 1}`}
                    className="ml-auto rounded-md p-1 text-[#7b6e97] transition-colors hover:bg-[#ff4d7d]/15 hover:text-[#ff4d7d]"
                    onClick={() => setDraft(d => ({ ...d, conditions: d.conditions.filter((_, j) => j !== i) }))}>
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              )
            })}
          </div>
          <button type="button" className={`${surfaceBtnCls} mt-2.5`}
            onClick={() => setDraft(d => ({ ...d, conditions: [...d.conditions, { field: 'auction_pct', op: 'gte', value: 0 }] }))}>
            <Plus className="h-3.5 w-3.5 text-[#2ee6a8]" /> 添加条件
          </button>
        </fieldset>

        {/* 排序与数量限制 */}
        <div className="k-sub-card flex flex-wrap items-center gap-2.5 px-3.5 py-3">
          <span className="text-[11.5px] font-medium text-[#7b6e97]">排序规则</span>
          <select aria-label="排序字段" className={`${selectCls} h-[30px]`} value={draft.sort.field}
            onChange={e => patch({ sort: { ...draft.sort, field: e.target.value } })}>
            {numericFields.map(x => <option key={x.name} value={x.name}>{fieldLabel(x)}</option>)}
          </select>
          <select aria-label="排序方向" className={`${selectCls} h-[30px]`} value={draft.sort.desc ? 'desc' : 'asc'}
            onChange={e => patch({ sort: { ...draft.sort, desc: e.target.value === 'desc' } })}>
            <option value="desc">降序</option>
            <option value="asc">升序</option>
          </select>
          <span className="ml-2 text-[11.5px] font-medium text-[#7b6e97]">最多出票</span>
          <input aria-label="最多出票数" type="number" min={1} max={500} className="k-input k-num h-[30px] w-20 px-2.5 text-[12px]"
            placeholder="不限" value={draft.limit ?? ''}
            onChange={e => {
              const v = numOrNull(e.target.value)
              patch({ limit: v == null ? null : Math.max(1, Math.min(500, Math.round(v))) })
            }} />
          <span className="text-[11px] text-[#7b6e97]">只</span>
        </div>

        {error && (
          <div role="alert" className="k-banner-err px-3.5 py-2 text-[11.5px]">{error}</div>
        )}

        {/* 内置 120/232 日历史回测结果面板 */}
        {btResult && (() => {
          const m: BacktestStats = btResult[btWin]
          const splitRows: [string, BacktestStats][] = [
            ['上半年 (样本内 IS)', btResult.is],
            ['下半年 (样本外 OOS)', btResult.oos],
            [`全样本 (${btResult.total_days}日)`, btResult.d232],
          ]
          return (
            <div className="k-sub-card space-y-3 p-3.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <BarChart3 className="h-3.5 w-3.5 text-[#ff8fc6]" />
                  <span className="text-[12px] font-semibold text-[#f7f3ff]">
                    TSP 本地日K历史回测 ({btResult.date_range[0]} ~ {btResult.date_range[1]})
                  </span>
                </div>
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => setBtWin('d120')}
                    className={`h-6 rounded-md px-2 text-[11px] font-medium transition-colors ${
                      btWin === 'd120'
                        ? 'bg-[#ff66b2]/20 text-[#ff8fc6] border border-[#ff66b2]/50'
                        : 'border border-[#e0ceff]/10 text-[#b6a8cf] hover:text-white'
                    }`}
                  >
                    近 120 日
                  </button>
                  <button
                    type="button"
                    onClick={() => setBtWin('d232')}
                    className={`h-6 rounded-md px-2 text-[11px] font-medium transition-colors ${
                      btWin === 'd232'
                        ? 'bg-[#ff66b2]/20 text-[#ff8fc6] border border-[#ff66b2]/50'
                        : 'border border-[#e0ceff]/10 text-[#b6a8cf] hover:text-white'
                    }`}
                  >
                    近 1 年 ({btResult.total_days}日)
                  </button>
                </div>
              </div>

              <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                <div className="rounded-lg border border-[#e0ceff]/10 bg-[#0c0815]/60 px-2.5 py-2">
                  <div className="text-[10.5px] text-[#7b6e97]">T+0 均值 / 胜率</div>
                  <div className={`k-num mt-0.5 text-[16px] font-bold ${btCls(m.t0)}`}>{fmtBtPct(m.t0)}</div>
                  <div className="k-num text-[10px] text-[#7b6e97]">
                    胜率 {m.t0_win == null ? '-' : `${m.t0_win}%`} · 超额 {fmtBtPct(m.t0_ex)}
                  </div>
                </div>
                <div className="rounded-lg border border-[#e0ceff]/10 bg-[#0c0815]/60 px-2.5 py-2">
                  <div className="text-[10.5px] text-[#7b6e97]">T+1 盘中冲高&gt;1%</div>
                  <div className="k-num mt-0.5 text-[16px] font-bold text-[#ff8fc6]">
                    {m.max_t1_1pct == null ? '-' : `${m.max_t1_1pct}%`}
                  </div>
                  <div className="text-[10px] text-[#7b6e97]">次日早盘止盈参考</div>
                </div>
                <div className="rounded-lg border border-[#e0ceff]/10 bg-[#0c0815]/60 px-2.5 py-2">
                  <div className="text-[10.5px] text-[#7b6e97]">总盈亏 (T+1收盘)</div>
                  <div className={`k-num mt-0.5 text-[16px] font-bold ${btCls(m.tot)}`}>{fmtBtPct(m.tot)}</div>
                  <div className="k-num text-[10px] text-[#7b6e97]">
                    胜率 {m.tot_win == null ? '-' : `${m.tot_win}%`} · 超额 {fmtBtPct(m.tot_ex)}
                  </div>
                </div>
                <div className="rounded-lg border border-[#e0ceff]/10 bg-[#0c0815]/60 px-2.5 py-2">
                  <div className="text-[10.5px] text-[#7b6e97]">日均出票 / 日超额</div>
                  <div className="k-num mt-0.5 text-[16px] font-bold text-[#f7f3ff]">{m.per_day} 只</div>
                  <div className="k-num text-[10px] text-[#7b6e97]">
                    {m.days}天 · 跑赢 {m.day_ex_win == null ? '-' : `${m.day_ex_win}%`}天
                  </div>
                </div>
              </div>

              <div className="overflow-x-auto rounded-lg border border-[#e0ceff]/10 bg-[#0c0815]/50">
                <table className="k-num w-full border-collapse text-right text-[11px]">
                  <thead>
                    <tr className="border-b border-[#e0ceff]/10 text-[10px] text-[#7b6e97]">
                      <th className="px-2.5 py-1.5 text-left font-medium">样本区间</th>
                      <th className="px-2 py-1.5 font-medium">天数/日均</th>
                      <th className="px-2 py-1.5 font-medium">T+0 (胜率)</th>
                      <th className="px-2 py-1.5 font-medium">T+0超额</th>
                      <th className="px-2 py-1.5 font-medium">总盈亏</th>
                      <th className="px-2.5 py-1.5 font-medium">冲高&gt;1%</th>
                    </tr>
                  </thead>
                  <tbody>
                    {splitRows.map(([lbl, r]) => (
                      <tr key={lbl} className="border-b border-[#e0ceff]/5 last:border-b-0 text-[#b6a8cf]">
                        <td className="px-2.5 py-1.5 text-left font-sans text-[#e9e0fb]">{lbl}</td>
                        <td className="px-2 py-1.5">{r.days}天 / {r.per_day}只</td>
                        <td className={`px-2 py-1.5 font-medium ${btCls(r.t0)}`}>
                          {fmtBtPct(r.t0)} ({r.t0_win == null ? '-' : `${r.t0_win}%`})
                        </td>
                        <td className={`px-2 py-1.5 ${btCls(r.t0_ex)}`}>{fmtBtPct(r.t0_ex)}</td>
                        <td className={`px-2 py-1.5 font-medium ${btCls(r.tot)}`}>{fmtBtPct(r.tot)}</td>
                        <td className="px-2.5 py-1.5 text-[#ff8fc6]">
                          {r.max_t1_1pct == null ? '-' : `${r.max_t1_1pct}%`}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {btResult.skipped_fields.length > 0 && (
                <div className="text-[10.5px] leading-relaxed text-[#7b6e97]">
                  注：日K历史回测以开盘价近似 9:25 竞价价，已自动跳过纯盘口字段（
                  {btResult.skipped_fields.map(f => byName.get(f)?.label ?? f).join('、')}
                  ），这些条件在 9:25 实盘筛选时正常生效。
                </div>
              )}
            </div>
          )
        })()}
      </div>

      {/* 弹窗底部操作栏 */}
      <div className="flex flex-wrap items-center gap-2 border-t border-[#e0ceff]/10 bg-[#0c0815]/55 px-5 py-3">
        <button type="button" className={surfaceBtnCls} disabled={runPreview.isPending} onClick={() => runPreview.mutate()}>
          <Eye className="h-3.5 w-3.5 text-[#38bdf8]" /> 预览命中
        </button>
        <button type="button" className={surfaceBtnCls} disabled={runBacktest.isPending} onClick={() => runBacktest.mutate()}>
          {runBacktest.isPending
            ? <Loader2 className="h-3.5 w-3.5 animate-spin text-[#ff8fc6]" />
            : <BarChart3 className="h-3.5 w-3.5 text-[#ff8fc6]" />}
          历史回测
        </button>
        {preview && (
          <span className="inline-flex items-center gap-1.5 text-[11.5px] text-[#b6a8cf]">
            <span className="h-1.5 w-1.5 rounded-full bg-[#2ee6a8]" />
            <span>{preview}</span>
          </span>
        )}
        {!isNew && draft.preset && (
          <button type="button" className={surfaceBtnCls} disabled={busy} onClick={() => reset.mutate()}>
            <RotateCcw className="h-3.5 w-3.5 text-[#c4b5fd]" /> 恢复默认
          </button>
        )}
        {!isNew && (
          <button type="button" className={`${surfaceBtnCls} hover:border-[#ff4d7d]/50 hover:text-[#ff85a6]`} disabled={busy}
            onClick={() => { if (window.confirm(`删除策略「${initial.name}」？`)) remove.mutate() }}>
            <Trash2 className="h-3.5 w-3.5" /> 删除
          </button>
        )}
        <span className="flex-1" />
        {!isNew && (
          <button type="button" className={surfaceBtnCls} disabled={busy} onClick={() => saveAs.mutate()}>
            <Copy className="h-3.5 w-3.5 text-[#ff8fc6]" /> 另存为
          </button>
        )}
        <button type="button" disabled={busy} onClick={() => save.mutate()}
          className="k-btn-primary inline-flex h-8 items-center gap-1.5 px-4 text-[12px] disabled:cursor-not-allowed disabled:opacity-50">
          <Save className="h-3.5 w-3.5" /> 保存
        </button>
      </div>
    </Modal>
  )
}
