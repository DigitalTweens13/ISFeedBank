import type { Sentiment, ReviewResult } from '../W05/topics'

export const maxPeriodDays = 1830
export const tones = ['positive', 'neutral', 'negative'] as const
export const labels = { positive: 'Позитивные', neutral: 'Нейтральные', negative: 'Негативные' }
export type Pair = ReviewResult['pairs'][number]
export type Status = 'completed' | 'failed' | 'queued' | 'awaiting_topics'
export type Decision = {
  topic_id: string
  reason: string
  case_id: string | null
  status: string | null
  direction: string | null
}
export interface Entry {
  decisions?: Decision[]
  automatic?: boolean
  externalId?: string
  line?: number
  publishedAt?: string
  source?: string | null
  rating?: number | null
  id: string
  date: string
  text: string
  pairs: Pair[]
  status: Status
}
export type Dataset = { entries: Entry[]; names: Map<string, string> }
export type Filter = { from: string; to: string; topic: string; period?: string }
export type Count = Record<Sentiment, number> & { reviews: number }
export type Day = Count & { date: string; hasData: boolean }
export type Row = Count & { id: string }
export const number = (n: number) => n.toLocaleString('ru-RU')
export const words = (n: number, a: string, b: string, c: string) =>
  n % 100 >= 11 && n % 100 <= 14 ? c : n % 10 === 1 ? a : n % 10 >= 2 && n % 10 <= 4 ? b : c
export const reviews = (n: number) => number(n) + ' ' + words(n, 'отзыв', 'отзыва', 'отзывов')
export const dateLabel = (date: string, long = false) =>
  new Intl.DateTimeFormat('ru-RU', { day: 'numeric', month: long ? 'long' : 'short', timeZone: 'UTC' })
    .format(new Date(date + 'T00:00:00Z'))
    .replace(/\.$/, '')
export const dateKey = (s: string) =>
  /^\d{4}-\d{2}-\d{2}$/.test(s) &&
  s >= '1900-01-01' &&
  Number.isFinite(Date.parse(s)) &&
  new Date(s).toISOString().slice(0, 10) === s
export function shift(s: string, n: number) {
  return new Date(Date.parse(s) + n * 86400000).toISOString().slice(0, 10)
}
export function duration(from: string, to: string) {
  return (Date.parse(to) - Date.parse(from)) / 86400000 + 1
}
export function latest(entries: Entry[]) {
  const to =
    entries.reduce((end, r) => (r.date > end ? r.date : end), '') ||
    new Date().toISOString().slice(0, 10)
  return { to, from: shift(to, -6), topic: '' }
}
export const empty = (): Count => ({ reviews: 0, positive: 0, neutral: 0, negative: 0 })
export function summarize(entries: Entry[], f: Filter) {
  const daily = new Map<string, Day>(),
    topics = new Map<string, Row>()
  const total = empty(),
    list: Entry[] = []
  let failed = 0,
    pending = 0
  const length = duration(f.from, f.to)
  if (!dateKey(f.from) || !dateKey(f.to) || length < 1 || length > maxPeriodDays)
    throw Error('Выберите период от 1 до ' + maxPeriodDays + ' дней.')
  for (let i = 0; i < length; i++) {
    const date = shift(f.from, i)
    daily.set(date, { date, hasData: false, ...empty() })
  }
  for (const r of entries) {
    const day = daily.get(r.date)
    if (!day) continue
    if (r.status !== 'completed') {
      if (r.status === 'failed') failed++
      else pending++
      continue
    }
    day.hasData = true
    const pairs = f.topic ? r.pairs.filter((p) => p.topic_id === f.topic) : r.pairs
    if (f.topic && !pairs.length) continue
    list.push(r)
    day.reviews++
    total.reviews++
    for (const { topic_id: id, sentiment: t } of pairs) {
      const row = topics.get(id) ?? { id, ...empty() }
      row.reviews++
      row[t]++
      topics.set(id, row)
      day[t]++
      total[t]++
    }
  }
  const ratings = total.positive + total.neutral + total.negative
  return {
    total,
    ratings,
    failed,
    pending,
    list: list.sort((a, b) => b.date.localeCompare(a.date)),
    rows: [...topics.values()].sort((a, b) => b.reviews - a.reviews),
    days: [...daily.values()],
  }
}
export type Stats = ReturnType<typeof summarize>
export function validatePairs(input: unknown): Pair[] {
  if (!Array.isArray(input)) throw Error('Нужен массив pairs с итоговыми оценками.')
  const seen = new Set<string>()
  return input.map((p) => {
    if (typeof p?.topic_id !== 'string' || !p.topic_id.trim() || !tones.includes(p.sentiment))
      throw Error('Проверьте topic_id и sentiment.')
    if (seen.has(p.topic_id)) throw Error('Для каждой темы нужна одна итоговая оценка.')
    seen.add(p.topic_id)
    return { topic_id: p.topic_id, sentiment: p.sentiment }
  })
}
export function readBatch(input: unknown, demo: boolean): Entry[] {
  if (!Array.isArray(input) || !input.length) throw Error('Нужен непустой JSON-массив отзывов.')
  const seen = new Set<string>()
  return input.map((item, i) => {
    try {
      if (
        typeof item?.review_id !== 'string' ||
        !item.review_id.trim() ||
        /[\/\\?#]/.test(item.review_id) ||
        /^\.{1,2}$/.test(item.review_id)
      )
        throw Error('Проверьте review_id.')
      if (seen.has(item.review_id)) throw Error('Повторяется review_id.')
      seen.add(item.review_id)
      if (typeof item.text !== 'string' || !item.text.trim()) throw Error('Заполните text.')
      if (typeof item.published_at !== 'string' || !dateKey(item.published_at))
        throw Error('Укажите published_at в формате ГГГГ-ММ-ДД.')
      return {
        id: item.review_id,
        text: item.text,
        date: item.published_at,
        pairs: demo ? validatePairs(item.pairs) : [],
        status: demo ? 'completed' : 'queued',
      }
    } catch (e) {
      throw Error('Запись ' + (i + 1) + '. ' + (e as Error).message)
    }
  })
}
