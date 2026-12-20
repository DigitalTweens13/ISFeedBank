import { startsBucket, type Unit } from './period.ts'
import { dateKey, number, shift, duration } from './model.ts'

import { directions, directionIds } from '../mobile/flow.ts'
export type Case = {
  case_id: string
  preview?: string
  direction: keyof typeof directions
  created_at: string
  due_at: string | null
  first_reaction_at: string | null
  closed_at: string | null
}
export type Closed = {
  case_id?: string
  preview?: string
  direction: Case['direction']
  date: string
  hours: number | null
}
export const examples: Closed[] = [
  { direction: 'cards', date: '2026-12-17', hours: 1.5 },
  { direction: 'cards', date: '2026-12-18', hours: 2.5 },
  { direction: 'branches', date: '2026-12-18', hours: 3 },
  { direction: 'mobile_app', date: '2026-12-19', hours: 0.5 },
  { direction: 'mortgage', date: '2026-12-15', hours: null },
]
export function closedCases(items: Case[]): Closed[] {
  return items.flatMap(({ case_id, preview, direction, created_at, first_reaction_at, closed_at }) => {
    if (closed_at === null) return []
    const date = closed_at.slice(0, 10)
    const hours =
      first_reaction_at === null
        ? null
        : (Date.parse(first_reaction_at) - Date.parse(created_at)) / 3600000
    if (
      !dateKey(date) ||
      !Object.hasOwn(directions, direction) ||
      (hours !== null &&
        (!Number.isFinite(hours) || hours < 0 || Date.parse(first_reaction_at!) > Date.parse(closed_at)))
    )
      throw Error('Проверьте направление и даты обращений в API.')
    return [{ case_id, preview, direction, date, hours }]
  })
}
export function csv(rows: (number | string)[][]) {
  function field(v: number | string) {
    if (typeof v === 'number') return String(v).replace('.', ',')
    const safe = /^\s*[+@=-]/.test(v) ? "'" + v : v
    return /[;"\r\n]/.test(safe) ? '"' + safe.replaceAll('"', '""') + '"' : safe
  }
  return '\ufeff' + rows.map((row) => row.map(field).join(';')).join('\r\n')
}

function measure(incoming: Case[], closed: Closed[], now: number) {
  const times = closed.flatMap((c) => (c.hours === null ? [] : [c.hours]))
  const answered = incoming.filter((c) => c.first_reaction_at !== null)
  const measured = answered.filter(
    (c) =>
      c.due_at &&
      Number.isFinite(Date.parse(c.due_at)) &&
      Number.isFinite(Date.parse(c.first_reaction_at!)),
  )
  const onTime = measured.filter((c) => Date.parse(c.first_reaction_at!) <= Date.parse(c.due_at!)).length
  return {
    received: incoming.length,
    closed: closed.length,
    timed: times.length,
    mean: times.length ? times.reduce((a, b) => a + b, 0) / times.length : null,
    answered: answered.length,
    overdue: incoming.filter(
      ({ due_at, first_reaction_at, closed_at }) =>
        !first_reaction_at && !closed_at && due_at && Date.parse(due_at) < now,
    ).length,
    measured: measured.length,
    onTime,
    sla: measured.length ? (100 * onTime) / measured.length : null,
  }
}
export function activity(items: Case[], demo: Closed[] = []) {
  const closed = [...closedCases(items), ...demo]
  const dates = new Set(closed.map((c) => c.date))
  for (const c of items) {
    const date = c.created_at.slice(0, 10)
    if (!dateKey(date) || !Object.hasOwn(directions, c.direction))
      throw Error('Проверьте даты и направления обращений.')
    dates.add(date)
  }
  const days = [...dates].sort()
  return { items, closed, range: days.length ? { from: days[0], to: days[days.length - 1] } : undefined }
}
export function processing(
  data: ReturnType<typeof activity>,
  from: string,
  to: string,
  now = Date.now(),
) {
  const inPeriod = (d: string) => d >= from && d <= to
  const incoming = data.items.filter((c) => inPeriod(c.created_at.slice(0, 10)))
  const selected = data.closed.filter((c) => inPeriod(c.date))
  const rows = directionIds.map((id) => ({
    id,
    name: directions[id],
    ...measure(
      incoming.filter((c) => c.direction === id),
      selected.filter((c) => c.direction === id),
      now,
    ),
  }))
  const total = measure(incoming, selected, now)
  const events = new Map<string, { date: string; received: number; closed: number }>()
  function count(date: string, key: 'received' | 'closed') {
    const d = events.get(date) ?? { date, received: 0, closed: 0 }
    d[key]++
    events.set(date, d)
  }
  for (const c of incoming) count(c.created_at.slice(0, 10), 'received')
  for (const c of selected) count(c.date, 'closed')
  const days = [...events.values()].sort((a, b) => a.date.localeCompare(b.date))
  function exportRow(name: string, m: typeof total) {
    return [
      name,
      m.closed,
      m.mean === null ? 'Нет данных' : +m.mean.toFixed(5),
      m.timed,
      m.received,
      m.answered,
      m.measured,
      m.onTime,
      m.sla === null ? 'Нет данных' : +m.sla.toFixed(1),
      m.overdue,
    ]
  }
  const download = [
    ['Период', from, to],
    [
      'Направление',
      'Закрыто',
      'Среднее время первой реакции у закрытых, ч',
      'Закрыто с известной реакцией',
      'Поступило',
      'Взято в работу из поступивших',
      'С известной реакцией и сроком',
      'Из них в срок',
      'В срок среди реакций с известным сроком, %',
      'Просрочено без реакции на момент отчёта',
    ],
    ...rows.map((r) => exportRow(r.name, r)),
    exportRow('Всего', total),
  ]
  return { total, rows, selected, days, download }
}

export function report(items: Closed[], from: string, to: string) {
  return processing({ items: [], closed: items, range: undefined }, from, to).rows.map((r) => [
    r.name,
    number(r.closed),
    r.mean === null ? 'Нет данных' : number(r.mean),
  ])
}

export function caseBuckets(days: ReturnType<typeof processing>['days'], unit: Unit) {
  const buckets: { date: string; end: string; received: number; closed: number }[] = []
  if (!days.length) return buckets
  const byDate = new Map(days.map((d) => [d.date, d]))
  const end = days[days.length - 1].date
  const count = duration(days[0].date, end)
  for (let i = 0; i < count; i++) {
    const date = shift(days[0].date, i)
    if (!buckets.length || startsBucket(date, unit))
      buckets.push({ date, end: date, received: 0, closed: 0 })
    const b = buckets[buckets.length - 1]
    b.end = date
    const d = byDate.get(date)
    if (d) {
      b.received += d.received
      b.closed += d.closed
    }
  }
  return buckets
}
