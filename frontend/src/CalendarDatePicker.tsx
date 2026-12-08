import { useEffect, useMemo, useRef, useState } from 'react'
import { Calendar, ChevronLeft, ChevronRight } from 'lucide-react'
import type { DateEntry } from './client'

const WEEKDAYS = ['日', '一', '二', '三', '四', '五', '六']

function shanghaiToday(): string {
  return new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(new Date())
}

function parseYM(iso: string): { year: number; month: number } {
  const m = /^(\d{4})-(\d{2})/.exec(iso)
  if (m) return { year: Number(m[1]), month: Number(m[2]) - 1 }
  const today = shanghaiToday()
  return { year: Number(today.slice(0, 4)), month: Number(today.slice(5, 7)) - 1 }
}

function pad2(n: number): string {
  return n < 10 ? `0${n}` : String(n)
}

function toIso(year: number, month: number, day: number): string {
  return `${year}-${pad2(month + 1)}-${pad2(day)}`
}

export interface CalendarDatePickerProps {
  dates: DateEntry[]
  value: string
  onChange: (date: string) => void
}

export function CalendarDatePicker({ dates, value, onChange }: CalendarDatePickerProps) {
  const today = shanghaiToday()
  const [open, setOpen] = useState(false)
  const [view, setView] = useState(() => parseYM(value || today))
  const wrapRef = useRef<HTMLDivElement>(null)

  const snapshotMap = useMemo(() => {
    const map = new Map<string, DateEntry>()
    for (const d of dates) {
      if (d.has_snapshot) map.set(d.date, d)
    }
    return map
  }, [dates])

  const selectableDates = useMemo(
    () => dates.filter(d => d.has_snapshot),
    [dates],
  )
  const idx = selectableDates.findIndex(d => d.date === value)
  const todayAvailable = snapshotMap.has(today)
  const latestDate = selectableDates[0]?.date ?? ''

  useEffect(() => {
    if (value) setView(parseYM(value))
  }, [value])

  useEffect(() => {
    if (!open) return
    const onPointerDown = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) {
        setOpen(false)
      }
    }
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false)
    }
    document.addEventListener('mousedown', onPointerDown)
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('mousedown', onPointerDown)
      document.removeEventListener('keydown', onKeyDown)
    }
  }, [open])

  const toggleOpen = () => {
    setOpen(prev => {
      const next = !prev
      if (next) setView(parseYM(value || latestDate || today))
      return next
    })
  }

  const shiftMonth = (delta: number) => {
    setView(v => {
      const d = new Date(v.year, v.month + delta, 1)
      return { year: d.getFullYear(), month: d.getMonth() }
    })
  }

  const firstWeekday = new Date(view.year, view.month, 1).getDay()
  const daysInMonth = new Date(view.year, view.month + 1, 0).getDate()

  const pick = (iso: string) => {
    onChange(iso)
    setOpen(false)
  }

  return (
    <div ref={wrapRef} className="relative inline-flex items-center gap-1.5">
      <div className={`k-date-stepper inline-flex items-center ${open ? 'is-open' : ''}`}>
        <button
          type="button"
          aria-label="前一天"
          className="k-step-btn inline-flex h-7 w-7 items-center justify-center disabled:cursor-not-allowed disabled:opacity-30"
          disabled={idx < 0 || idx >= selectableDates.length - 1}
          onClick={() => onChange(selectableDates[idx + 1].date)}
        >
          <ChevronLeft className="h-3.5 w-3.5" />
        </button>

        <button
          type="button"
          aria-label="选择日期"
          aria-expanded={open}
          aria-haspopup="dialog"
          onClick={toggleOpen}
          className="k-date-trigger k-num inline-flex h-7 items-center gap-1.5 px-2.5 text-[12.5px] font-semibold"
        >
          <Calendar className="h-3.5 w-3.5 shrink-0 text-[#ff8fc6]" />
          <span className={value ? 'text-[#f7f3ff]' : 'text-[#7b6e97]'}>
            {value || '暂无数据'}
          </span>
        </button>

        <button
          type="button"
          aria-label="后一天"
          className="k-step-btn inline-flex h-7 w-7 items-center justify-center disabled:cursor-not-allowed disabled:opacity-30"
          disabled={idx <= 0}
          onClick={() => onChange(selectableDates[idx - 1].date)}
        >
          <ChevronRight className="h-3.5 w-3.5" />
        </button>
      </div>

      <button
        type="button"
        disabled={!todayAvailable}
        title={todayAvailable ? `跳转到今天 (${today})` : '今日暂无快照'}
        onClick={() => pick(today)}
        className={`k-today-btn inline-flex h-8 items-center px-2.5 text-[12px] font-medium disabled:cursor-not-allowed disabled:opacity-35 ${
          todayAvailable && value === today ? 'is-active' : ''
        }`}
      >
        今天
      </button>

      {open && (
        <div
          role="dialog"
          aria-label="选择交易日"
          className="k-cal-popover absolute left-0 top-[calc(100%+8px)] z-50 w-[304px] p-3.5"
        >
          <div className="mb-3 flex items-center justify-between">
            <button
              type="button"
              aria-label="上个月"
              onClick={() => shiftMonth(-1)}
              className="k-cal-nav inline-flex h-7 w-7 items-center justify-center"
            >
              <ChevronLeft className="h-3.5 w-3.5" />
            </button>
            <span className="text-[13.5px] font-bold tracking-[0.02em] text-[#f7f3ff]">
              {view.year}年{view.month + 1}月
            </span>
            <button
              type="button"
              aria-label="下个月"
              onClick={() => shiftMonth(1)}
              className="k-cal-nav inline-flex h-7 w-7 items-center justify-center"
            >
              <ChevronRight className="h-3.5 w-3.5" />
            </button>
          </div>

          <div className="mb-1.5 grid grid-cols-7 text-center text-[11px] font-medium text-[#7b6e97]">
            {WEEKDAYS.map(w => (
              <div key={w} className="py-0.5">{w}</div>
            ))}
          </div>

          <div className="grid grid-cols-7 gap-1 text-center">
            {Array.from({ length: firstWeekday }).map((_, i) => (
              <div key={`empty-${i}`} />
            ))}
            {Array.from({ length: daysInMonth }, (_, i) => {
              const day = i + 1
              const iso = toIso(view.year, view.month, day)
              const entry = snapshotMap.get(iso)
              const enabled = Boolean(entry)
              const selected = iso === value
              const isToday = iso === today

              const cls = [
                'k-cal-cell k-num relative flex h-[34px] w-full flex-col items-center justify-center text-[12px]',
                selected ? 'is-selected' : enabled ? 'is-avail' : 'is-disabled',
                isToday ? 'is-today' : '',
              ].join(' ')

              return (
                <button
                  key={iso}
                  type="button"
                  disabled={!enabled}
                  aria-label={iso}
                  aria-pressed={selected}
                  title={
                    enabled
                      ? entry?.has_picks
                        ? `${iso} · 有快照（含正式出票）`
                        : `${iso} · 有快照`
                      : `${iso} · 无快照或非交易日`
                  }
                  onClick={() => pick(iso)}
                  className={cls}
                >
                  <span>{day}</span>
                  {enabled && (
                    <span
                      className={`absolute bottom-[3.5px] h-1 w-1 rounded-full ${
                        selected
                          ? 'bg-white'
                          : entry?.has_picks
                            ? 'bg-[#ff66b2]'
                            : 'bg-[#c4b5fd]'
                      }`}
                    />
                  )}
                </button>
              )
            })}
          </div>

          <div className="mt-3 flex items-center justify-between gap-2 border-t border-[#e0ceff]/10 pt-2.5 text-[11px] text-[#7b6e97]">
            <span>灰色为无快照或非交易日，不可选</span>
            {latestDate && latestDate !== value && (
              <button
                type="button"
                onClick={() => pick(latestDate)}
                className="shrink-0 rounded px-1 py-0.5 font-semibold text-[#ff8fc6] transition-colors hover:bg-[#ff66b2]/15 hover:text-white"
              >
                最新
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
