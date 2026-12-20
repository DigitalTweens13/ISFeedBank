import { tones, type Row, type Entry, type Filter } from './model.ts'

export const topicColumns = ['topic', 'reviews', ...tones] as const
export type SortColumn = (typeof topicColumns)[number]
export type TopicSort = { column: SortColumn; ascending: boolean } | null
export const defaultSort: TopicSort = null

const sortKey = 'isfeed.topicSort'
export function restoreSort(): TopicSort {
  try {
    const saved = JSON.parse(sessionStorage.getItem(sortKey) ?? 'null')
    if (saved && topicColumns.includes(saved.column) && typeof saved.ascending === 'boolean')
      return { column: saved.column, ascending: saved.ascending }
  } catch {
    /* Storage is optional for local previews. */
  }
  return defaultSort
}
export function rememberSort(sort: TopicSort) {
  try {
    if (sort) sessionStorage.setItem(sortKey, JSON.stringify(sort))
    else sessionStorage.removeItem(sortKey)
  } catch {
    /* The in-memory preference still works. */
  }
}

export function nextSort(sort: TopicSort, column: SortColumn): TopicSort {
  if (sort?.column !== column) return { column, ascending: true }
  return sort.ascending ? { column, ascending: false } : defaultSort
}
const ru = new Intl.Collator('ru', { numeric: true, sensitivity: 'base' })
export function sortTopics(rows: Row[], sort: TopicSort, name: (id: string) => string) {
  if (!sort) return rows
  const { column, ascending } = sort
  return [...rows].sort((a, b) => {
    const byName = () => ru.compare(name(a.id), name(b.id))
    const result = column === 'topic' ? byName() : a[column] - b[column]
    return (ascending ? result : -result) || byName() || ru.compare(a.id, b.id)
  })
}

export const outcomeLabels = {
  registered: 'Обращения',
  no_route: 'Без маршрута',
  outside_scope: 'Вне направления',
}
export function outcomeFilter(value: string | null) {
  return value && Object.hasOwn(outcomeLabels, value) ? (value as keyof typeof outcomeLabels) : undefined
}
export const reviewKeys = ['tone', 'rating', 'source', 'outcome'] as const
export type ReviewKey = (typeof reviewKeys)[number]
export type RegistryFilters = Partial<Record<ReviewKey, string>>
const keys = ['topic', ...reviewKeys] as const
type Field = (typeof keys)[number]
export type ReviewOptions = Record<Field, Set<string>>
const sourceId = (entry: Entry) => entry.source || 'unknown'
const ratingId = (entry: Entry) => String(entry.rating ?? 'none')

export function reviewParams(params: URLSearchParams, entries: Entry[]): RegistryFilters {
  const values: RegistryFilters = {}
  for (const key of reviewKeys) {
    const value = params.get(key)
    if (!value) continue
    const exists = entries.some((row) => {
      if (row.status !== 'completed') return false
      switch (key) {
        case 'source':
          return sourceId(row) === value
        case 'rating':
          return ratingId(row) === value
        case 'tone':
          return row.pairs.length ? row.pairs.some((p) => p.sentiment === value) : value === 'unassigned'
        case 'outcome':
          return row.decisions?.some((d) => d.reason === value)
      }
    })
    if (exists) values[key] = value
  }
  return values
}

// Each menu ignores only its own constraint. A complaint and a sentiment
// can match together only when they refer to the same topic in this review.
export function filterReviews(rows: Entry[], topic: string, values: RegistryFilters, search: string) {
  const term = search.trim().toLocaleLowerCase('ru')
  const prefix = term
    .replace(/^№\s*/, '')
    .replace(/(?:…|\.{3})$/, '')
    .trim()
  const selected = { ...values, topic }
  const options: ReviewOptions = {
    topic: new Set(),
    tone: new Set(),
    source: new Set(),
    rating: new Set(),
    outcome: new Set(),
  }
  let decisions = 0
  const list = rows.filter((row) => {
    if (row.status !== 'completed') return false
    const textMatch = !term || row.text.toLocaleLowerCase('ru').includes(term)
    if (!textMatch && (!prefix || !row.decisions?.length)) return false
    const source = sourceId(row)
    const rating = ratingId(row)
    let included = false
    // A review without a topic still participates in source, rating and tone filters.
    for (const pair of row.pairs.length ? row.pairs : [undefined]) {
      const decision = pair && row.decisions?.find((d) => d.topic_id === pair.topic_id)
      if (!textMatch && !decision?.case_id?.startsWith(prefix)) continue
      const item = {
        source,
        rating,
        topic: pair?.topic_id,
        tone: pair?.sentiment ?? 'unassigned',
        outcome: decision?.reason,
      }
      let mismatch: Field | undefined
      let multiple = false
      for (const key of keys) {
        if (!selected[key] || selected[key] === item[key]) continue
        if (mismatch) {
          multiple = true
          break
        }
        mismatch = key
      }
      if (multiple) continue
      if (mismatch) {
        const alternative = item[mismatch]
        if (alternative) options[mismatch].add(alternative)
        continue
      }
      for (const key of keys) {
        const value = item[key]
        if (value) options[key].add(value)
      }
      included = true
      if (decision && values.outcome) decisions++
    }
    return included
  })
  return { list, decisions, options }
}

// Changing dates can invalidate several selections at once. Keep the topic
// first, then retain compatible filters in the order shown in the registry.
export function filtersForPeriod(entries: Entry[], range: Filter, previous: RegistryFilters) {
  const rows = entries.filter(
    (row) => row.date >= range.from && row.date <= range.to && row.status === 'completed',
  )
  const topic = rows.some((row) => row.pairs.some((p) => p.topic_id === range.topic)) ? range.topic : ''
  const values: RegistryFilters = {}
  for (const key of reviewKeys) {
    const value = previous[key]
    if (value && filterReviews(rows, topic, values, '').options[key].has(value)) values[key] = value
  }
  return { topic, values }
}
