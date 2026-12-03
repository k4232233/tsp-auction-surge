import { useMemo, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Copy, Eye, Plus, RotateCcw, Save, Trash2, X } from 'lucide-react'
import { Modal } from './host/Modal'
import {
  surgeApi, surgeKeys,
  type Condition, type FieldMeta, type Meta, type NumericOp, type Strategy, type StringOp,
} from './client'

const YI = 100_000_000

const inputCls =
  'h-7 rounded border border-border bg-base px-2 text-[11px] text-foreground outline-none focus:border-accent/60'
const btnCls =
  'inline-flex h-7 items-center gap-1 rounded border border-border bg-base px-2 text-[11px] text-secondary transition-colors hover:text-foreground disabled:opacity-50'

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
  onClose: () => void
  onSaved: (s: Strategy) => void
  onDeleted: (id: string) => void
}

export function StrategyEditor({ meta, initial, previewDate, onClose, onSaved, onDeleted }: Props) {
  const qc = useQueryClient()
  // 编辑态按输入单位 (万元) 展示, 提交时换回存储单位 (元)
  const toEdit = (s: Strategy) => convertConditions(structuredClone(s), meta.fields, false)
  const [draft, setDraft] = useState<Strategy>(() => toEdit(initial))
  const stored = () => convertConditions(draft, meta.fields, true)
  const [error, setError] = useState<string | null>(null)
  const [preview, setPreview] = useState<string | null>(null)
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
    onSuccess: s => { setDraft(toEdit(s)); void invalidate() },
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
      panelClassName="w-[94vw] max-w-3xl max-h-[90vh] overflow-y-auto bg-surface border border-border rounded-card shadow-xl"
    >
      <div className="flex items-center justify-between border-b border-border px-4 py-3">
        <h2 id="auction-surge-editor-title" className="text-sm font-semibold text-foreground">
          {isNew ? '新建策略' : `编辑策略 · ${initial.name}`}
        </h2>
        <button type="button" aria-label="关闭" onClick={onClose} className="text-muted hover:text-foreground">
          <X className="h-4 w-4" />
        </button>
      </div>

      <div className="space-y-4 px-4 py-3 text-[11px] text-secondary">
        <div className="grid gap-2 sm:grid-cols-[1fr_2fr]">
          <label className="flex flex-col gap-1">
            <span>名称</span>
            <input className={inputCls} value={draft.name} maxLength={40}
              onChange={e => patch({ name: e.target.value })} />
          </label>
          <label className="flex flex-col gap-1">
            <span>说明</span>
            <input className={inputCls} value={draft.description} maxLength={300}
              onChange={e => patch({ description: e.target.value })} />
          </label>
        </div>

        <fieldset className="rounded border border-border/60 p-3">
          <legend className="px-1 text-[11px] font-medium text-foreground">基础过滤</legend>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
            <label className="inline-flex items-center gap-1.5">
              <input type="checkbox" checked={draft.base.exclude_st}
                onChange={e => patchBase({ exclude_st: e.target.checked })} />
              剔除 ST / *ST
            </label>
            <label className="inline-flex items-center gap-1.5">
              <input type="checkbox" checked={draft.base.valid_trade}
                onChange={e => patchBase({ valid_trade: e.target.checked })} />
              剔除停牌 / 零成交
            </label>
            <label className="inline-flex items-center gap-1.5">
              <input type="checkbox" checked={draft.base.exclude_star_bj}
                onChange={e => patchBase({ exclude_star_bj: e.target.checked })} />
              剔除科创板 / 北交所
            </label>
            <span className="inline-flex items-center gap-1.5">
              <label className="inline-flex items-center gap-1.5">
                <input type="checkbox" checked={cap.enabled}
                  onChange={e => patchBase({ float_cap: { ...cap, enabled: e.target.checked } })} />
                流通市值
              </label>
              <input aria-label="流通市值下限(亿)" className={`${inputCls} w-16`} disabled={!cap.enabled}
                value={cap.min == null ? '' : String(cap.min / YI)}
                onChange={e => {
                  const v = numOrNull(e.target.value)
                  patchBase({ float_cap: { ...cap, min: v == null ? null : v * YI } })
                }} />
              ~
              <input aria-label="流通市值上限(亿)" className={`${inputCls} w-16`} disabled={!cap.enabled}
                value={cap.max == null ? '' : String(cap.max / YI)}
                onChange={e => {
                  const v = numOrNull(e.target.value)
                  patchBase({ float_cap: { ...cap, max: v == null ? null : v * YI } })
                }} />
              亿
            </span>
          </div>
        </fieldset>

        <fieldset className="rounded border border-border/60 p-3">
          <legend className="px-1 text-[11px] font-medium text-foreground">条件（全部满足）</legend>
          <div className="space-y-1.5">
            {draft.conditions.map((c, i) => {
              const f = byName.get(c.field)
              const isStr = f?.dtype === 'string'
              const ops = isStr ? meta.ops.string : meta.ops.numeric
              return (
                <div key={i} className="flex flex-wrap items-center gap-1.5">
                  <select aria-label={`条件${i + 1}字段`} className={inputCls} value={c.field}
                    onChange={e => changeField(i, e.target.value)}>
                    {fields.map(x => <option key={x.name} value={x.name}>{fieldLabel(x)}</option>)}
                  </select>
                  <select aria-label={`条件${i + 1}运算符`} className={inputCls} value={c.op}
                    onChange={e => {
                      const op = e.target.value as NumericOp | StringOp
                      setCond(i, op === 'between'
                        ? { ...c, op, value2: c.value2 ?? c.value }
                        : { field: c.field, op, value: c.value })
                    }}>
                    {ops.map(op => <option key={op} value={op}>{opLabel(op)}</option>)}
                  </select>
                  {isStr ? (
                    <input aria-label={`条件${i + 1}值`} className={`${inputCls} w-28`} value={String(c.value)}
                      maxLength={40} onChange={e => setCond(i, { ...c, value: e.target.value })} />
                  ) : (
                    <input aria-label={`条件${i + 1}值`} type="number" step="any" className={`${inputCls} w-28`}
                      value={String(c.value)}
                      onChange={e => setCond(i, { ...c, value: e.target.value })} />
                  )}
                  {c.op === 'between' && (
                    <>
                      <span>~</span>
                      <input aria-label={`条件${i + 1}上限`} type="number" step="any" className={`${inputCls} w-28`}
                        value={String(c.value2 ?? '')}
                        onChange={e => setCond(i, { ...c, value2: e.target.value })} />
                    </>
                  )}
                  {f && inputUnit(f) && <span className="text-muted">{inputUnit(f)}</span>}
                  <button type="button" aria-label={`删除条件${i + 1}`}
                    className="ml-auto text-muted hover:text-danger"
                    onClick={() => setDraft(d => ({ ...d, conditions: d.conditions.filter((_, j) => j !== i) }))}>
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              )
            })}
          </div>
          <button type="button" className={`${btnCls} mt-2`}
            onClick={() => setDraft(d => ({ ...d, conditions: [...d.conditions, { field: 'auction_pct', op: 'gte', value: 0 }] }))}>
            <Plus className="h-3 w-3" /> 添加条件
          </button>
        </fieldset>

        <div className="flex flex-wrap items-center gap-2">
          <span>排序</span>
          <select aria-label="排序字段" className={inputCls} value={draft.sort.field}
            onChange={e => patch({ sort: { ...draft.sort, field: e.target.value } })}>
            {numericFields.map(x => <option key={x.name} value={x.name}>{fieldLabel(x)}</option>)}
          </select>
          <select aria-label="排序方向" className={inputCls} value={draft.sort.desc ? 'desc' : 'asc'}
            onChange={e => patch({ sort: { ...draft.sort, desc: e.target.value === 'desc' } })}>
            <option value="desc">降序</option>
            <option value="asc">升序</option>
          </select>
          <span className="ml-3">最多出票</span>
          <input aria-label="最多出票数" type="number" min={1} max={500} className={`${inputCls} w-20`}
            placeholder="不限" value={draft.limit ?? ''}
            onChange={e => {
              const v = numOrNull(e.target.value)
              patch({ limit: v == null ? null : Math.max(1, Math.min(500, Math.round(v))) })
            }} />
          <span className="text-muted">只</span>
        </div>

        {error && <div role="alert" className="rounded border border-danger/30 bg-danger/10 px-3 py-1.5 text-danger">{error}</div>}
        {preview && <div className="text-muted">{preview}</div>}
      </div>

      <div className="flex flex-wrap items-center gap-1.5 border-t border-border px-4 py-3">
        <button type="button" className={btnCls} disabled={runPreview.isPending} onClick={() => runPreview.mutate()}>
          <Eye className="h-3 w-3" /> 预览命中
        </button>
        {!isNew && draft.preset && (
          <button type="button" className={btnCls} disabled={busy} onClick={() => reset.mutate()}>
            <RotateCcw className="h-3 w-3" /> 恢复默认
          </button>
        )}
        {!isNew && (
          <button type="button" className={`${btnCls} hover:text-danger`} disabled={busy}
            onClick={() => { if (window.confirm(`删除策略「${initial.name}」？`)) remove.mutate() }}>
            <Trash2 className="h-3 w-3" /> 删除
          </button>
        )}
        <span className="flex-1" />
        {!isNew && (
          <button type="button" className={btnCls} disabled={busy} onClick={() => saveAs.mutate()}>
            <Copy className="h-3 w-3" /> 另存为
          </button>
        )}
        <button type="button" disabled={busy} onClick={() => save.mutate()}
          className="inline-flex h-7 items-center gap-1 rounded bg-accent px-3 text-[11px] font-medium text-white hover:bg-accent/90 disabled:opacity-50">
          <Save className="h-3 w-3" /> 保存
        </button>
      </div>
    </Modal>
  )
}
