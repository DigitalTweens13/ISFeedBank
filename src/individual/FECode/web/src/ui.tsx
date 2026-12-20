import { useRef, useLayoutEffect } from 'react'
import { PeriodPicker } from './PeriodPicker.tsx'
import type { Range } from './period.ts'
import { dateLabel, type Filter } from './model.ts'
import { nameOf } from './source.ts'
const paths = {
  asc: 'M12 20V4m-6 6 6-6 6 6',
  desc: 'M12 4v16m-6-6 6 6 6-6',
  sliders: 'M3 7h3m4 0h11M3 17h11m4 0h3M10 7a2 2 0 1 1-4 0 2 2 0 1 1 4 0m8 10a2 2 0 1 1-4 0 2 2 0 1 1 4 0',
  sort: 'M7 9l5-5 5 5M7 15l5 5 5-5',
  search: 'M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0M16 16l5 5',
  bolt: 'M13.5 2 4 14h7l-1 8 10-13h-7z',
  upload: 'M12 17V3M7 8l5-5 5 5M3 15v4a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-4',
  report: 'M5 3h14v18H5zM9 16v-3m3 3V8m3 8v-6',
  help: 'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0M9 9a3 3 0 1 1 5 2.2c-1 .7-2 1-2 2.3M12 17h.01',
  diagonal: 'M6 18 18 6M6 6h12v12',
  clock: 'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0M12 6v6l4 2',
  timer: 'M20 13a8 8 0 1 1-16 0 8 8 0 0 1 16 0M12 9v4m0 3v.2M9 2h6m3 5 2-2',
  inbox: 'M3 13 6 4h12l3 9v6H3zM3 13h5l2 3h4l2-3h5',
  flag: 'M5 22V4q4-3 8-1t7 0v11q-3 2-7 0t-8 1',
  work: 'M4 7h16q2 0 2 2v9q0 2-2 2H4q-2 0-2-2V9q0-2 2-2M9 7V4h6v3M2 12q10 4 20 0M12 13v3',
  person: 'M16 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0M4 21a8 7 0 0 1 16 0',
  phone: 'M7 2h10q2 0 2 2v16q0 2-2 2H7q-2 0-2-2V4q0-2 2-2M10 18h4',
  card: 'M4 5h16q2 0 2 2v10q0 2-2 2H4q-2 0-2-2V7q0-2 2-2M2 10h20M6 15h4',
  house: 'M3 11 12 3l9 8M5 9v12h5v-6h4v6h5V9',
  bank: 'M2 9l10-6 10 6H2zM5 12v6m5-6v6m4-6v6m5-6v6M2 21h20',
  arrow: 'M5 12h14m-6-6 6 6-6 6',
  back: 'M19 12H5m6-6-6 6 6 6',
  right: 'M9 6l6 6-6 6',
  down: 'M6 9l6 6 6-6',
  calendar: 'M5 5h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V7q0-2 2-2M7 3v4m10-4v4M3 10h18',
  check: 'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0M8 12l3 3 5-6',
  close: 'M6 6l12 12M6 18 18 6',
  download: 'M12 3v12m-5-5 5 5 5-5m-14 6v3q0 2 2 2h14q2 0 2-2v-3',
  reload: 'M20 5v6h-6m6 0a8 8 0 1 0-1 6',
}
export function Icon({ id }: { id: keyof typeof paths }) {
  return (
    <svg
      aria-hidden="true"
      width="18"
      height="18"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.85"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d={paths[id]} />
    </svg>
  )
}
export function Key({ kind, children }: { kind: string; children: React.ReactNode }) {
  return (
    <span className="key">
      <i className={kind} aria-hidden="true" />
      {children}
    </span>
  )
}
export function href(page: string, f: Filter | undefined, extra: Record<string, string> = {}) {
  const q = new URLSearchParams({
    ...(!f ? {} : f.period ? { period: f.period } : { from: f.from, to: f.to }),
    ...(f?.topic ? { topic: f.topic } : {}),
    ...extra,
  })
  return '#' + page + (q.size ? '?' + q : '')
}
export function rangeLabel({ from, to }: Range) {
  const suffix = ' ' + to.slice(0, 4)
  if (from === to) return dateLabel(to, true) + suffix
  if (from.slice(0, 7) === to.slice(0, 7))
    return Number(from.slice(8)) + '–' + dateLabel(to, true) + suffix
  return (
    dateLabel(from, true) +
    (from.slice(0, 4) !== to.slice(0, 4) ? ' ' + from.slice(0, 4) : '') +
    ' — ' +
    dateLabel(to, true) +
    suffix
  )
}
export interface FilterProps {
  filter: Filter
  names: Map<string, string>
  ids: string[]
  available?: Range
  change: (f: Filter) => void
}
export function Filters({ filter, ids, names, change, available }: FilterProps) {
  return (
    <div className="filters">
      <label>
        <select
          name="topic"
          aria-label="Тема"
          value={filter.topic}
          onChange={(e) => change({ ...filter, topic: e.target.value })}
        >
          <option value="">Все темы</option>
          {ids.map((id) => (
            <option key={id} value={id}>
              {nameOf(names, id)}
            </option>
          ))}
        </select>
        <Icon id="down" />
      </label>
      <PeriodPicker
        value={filter}
        data={available}
        apply={(range) => change({ topic: filter.topic, ...range })}
      />
    </div>
  )
}

export function useDisclosure() {
  const root = useRef<HTMLDetailsElement>(null)
  useLayoutEffect(() => {
    function dismiss(e: Event) {
      if (root.current?.open && !root.current.contains(e.target as Node)) root.current.open = false
    }
    function key(e: KeyboardEvent) {
      if (e.key === 'Escape' && root.current?.open) {
        root.current.open = false
        root.current.querySelector('summary')?.focus()
      }
    }
    document.addEventListener('pointerdown', dismiss)
    document.addEventListener('focusin', dismiss)
    document.addEventListener('keydown', key)
    return () => {
      document.removeEventListener('pointerdown', dismiss)
      document.removeEventListener('focusin', dismiss)
      document.removeEventListener('keydown', key)
    }
  }, [])
  return root
}
