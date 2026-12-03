import { expect, it } from 'vitest'
import type { FieldMeta, Strategy } from './client'
import { convertConditions } from './StrategyEditor'

const fields: FieldMeta[] = [
  { name: 'auction_amount', dtype: 'float', label: '竞价额', unit: '元', input_unit: '万元', input_scale: 10_000 },
  { name: 'auction_price', dtype: 'float', label: '竞价价', unit: '元', input_unit: '元', input_scale: 1 },
  { name: 'auction_pct', dtype: 'float', label: '竞价涨幅', unit: '%', input_unit: '%', input_scale: 1 },
]

const strategy = (conditions: Strategy['conditions']): Strategy => ({
  id: 's', name: 's', description: '', preset: false,
  base: { exclude_st: true, valid_trade: true, float_cap: { enabled: false, min: null, max: null }, exclude_star_bj: false },
  conditions, sort: { field: 'auction_pct', desc: true }, limit: null,
})

it('shows money conditions in 万元 and stores them in 元', () => {
  const stored = strategy([
    { field: 'auction_amount', op: 'between', value: 15_000_000, value2: 30_000_000 },
    { field: 'auction_price', op: 'gte', value: 10 },
    { field: 'auction_pct', op: 'between', value: 2, value2: 7.5 },
  ])
  const edit = convertConditions(stored, fields, false)
  expect(edit.conditions[0]).toMatchObject({ value: 1500, value2: 3000 })
  expect(edit.conditions[1].value).toBe(10) // 价格是元/股, 不缩放
  expect(edit.conditions[2]).toMatchObject({ value: 2, value2: 7.5 })
  expect(convertConditions(edit, fields, true)).toEqual(stored)
})

it('converts typed text and keeps invalid input for backend validation', () => {
  const edit = strategy([
    { field: 'auction_amount', op: 'gte', value: '0.1' },
    { field: 'auction_amount', op: 'gte', value: 'abc' },
  ])
  const out = convertConditions(edit, fields, true)
  expect(out.conditions[0].value).toBe(1000)
  expect(out.conditions[1].value).toBe('abc')
})
