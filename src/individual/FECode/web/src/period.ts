import { maxPeriodDays, dateKey, duration, empty, shift, tones, type Day, type Entry } from './model.ts'

export type Range = { from: string; to: string; period?: string }
export const validRange = ({ from, to }: Range) =>
  dateKey(from) && dateKey(to) && from <= to && duration(from, to) <= maxPeriodDays
export function dataRange(entries: Entry[]): Range | undefined {
  if (!entries.length) return
  let from = entries[0].date,
    to = from
  for (const { date } of entries) {
    if (date < from) from = date
    if (date > to) to = date
  }
  return { from, to }
}

export function localDay(now = new Date()) {
  return new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10)
}
export const monthStart = (d: string) => d.slice(0, 7) + '-01'
export const mondayIndex = (d: string) => (new Date(d).getUTCDay() + 6) % 7
export function monthAt(d: string, step: number) {
  const first = new Date(monthStart(d))
  first.setUTCMonth(first.getUTCMonth() + step)
  return first.toISOString().slice(0, 10)
}
export function presets(today: string, data?: Range) {
  const monday = shift(today, -mondayIndex(today))
  const first = monthStart(today)
  const year = today.slice(0, 4) + '-01-01'
  const priorYear = monthAt(year, -12)
  const lastYearDate = monthAt(today, -12)
  const anniversary = lastYearDate.slice(0, 8) + today.slice(-2)
  // Day-grain API includes both endpoints. Seven days includes today and six previous days.
  return [
    { period: 'today', label: 'Сегодня', from: today, to: today },
    { period: 'yesterday', label: 'Вчера', from: shift(today, -1), to: shift(today, -1) },
    { period: 'this_week', label: 'Эта неделя', from: monday, to: shift(monday, 6) },
    { period: 'last_week', label: 'Прошлая неделя', from: shift(monday, -7), to: shift(monday, -1) },
    { period: 'this_month', label: 'Этот месяц', from: first, to: shift(monthAt(first, 1), -1) },
    { period: 'last_month', label: 'Прошлый месяц', from: monthAt(first, -1), to: shift(first, -1) },
    { period: 'this_year', label: 'Этот год', from: year, to: year.slice(0, 4) + '-12-31' },
    { period: 'last_year', label: 'Прошлый год', from: priorYear, to: shift(year, -1) },
    ...[7, 14, 30, 60, 90].map((n) => ({
      period: 'last_' + n + '_days',
      label: 'Последние ' + n + ' дней',
      from: shift(today, 1 - n),
      to: today,
    })),
    {
      period: 'last_12_months',
      label: 'Последние 12 месяцев',
      from: dateKey(anniversary) ? shift(anniversary, 1) : monthAt(lastYearDate, 1),
      to: today,
    },
    ...(data && validRange(data)
      ? [{ period: 'all', label: 'Все данные', from: data.from, to: data.to }]
      : []),
  ]
}
export function resolveRange(
  today: string,
  data: Range | undefined,
  period: string | null,
  from: string | null,
  to: string | null,
): Range | undefined {
  const options = presets(today, data)
  const dynamic = options.find((p) => p.period === period)
  if (dynamic) return dynamic
  if (from && to && validRange({ from, to })) return { from, to }
  if (!data) return
  const recent = options.find((p) => p.period === 'last_30_days')!
  if (data.from < recent.from && data.to >= recent.from && data.to <= today) return recent
  return validRange(data) ? data : undefined
}
// Cut only the trailing dates without source reviews. A selected topic can have
// zero matches on a day with data, and internal gaps must keep their original slots.
export function throughLastData(days: Day[]) {
  let end = days.length
  while (end > 0 && !days[end - 1].hasData) end--
  return end === days.length ? days : days.slice(0, end)
}

export type Unit = 'day' | 'week' | 'month' | 'quarter'
export type Bucket = Day & { end: string }
export function unitFor(days: number, width: number): Unit {
  const slots = Math.max(14, Math.floor((width - 44) / 17))
  return days <= Math.min(slots, 31)
    ? 'day'
    : Math.ceil((days + 6) / 7) <= Math.min(slots, 26)
      ? 'week'
      : Math.ceil(days / 30) + 1 <= Math.floor(width / 14)
        ? 'month'
        : 'quarter'
}
export function startsBucket(date: string, unit: Unit) {
  return (
    unit === 'day' ||
    (unit === 'week' && mondayIndex(date) === 0) ||
    (unit === 'month' && date.endsWith('-01')) ||
    (unit === 'quarter' && /-(01|04|07|10)-01$/.test(date))
  )
}
// Days cover the inclusive range. Partial weeks/months must not bring in adjacent reviews.
export function groupDays(days: Day[], unit: Unit) {
  const result: Bucket[] = []
  for (const d of days) {
    let bucket = result.at(-1)
    if (!bucket || startsBucket(d.date, unit)) {
      bucket = { ...empty(), date: d.date, end: d.date, hasData: false }
      result.push(bucket)
    }
    bucket.end = d.date
    bucket.hasData ||= d.hasData
    bucket.reviews += d.reviews
    for (const t of tones) bucket[t] += d[t]
  }
  return result
}
