import { sessionFetch } from '../mobile/session.ts'
import type { Case } from './report.ts'
import {
  tones,
  validatePairs,
  dateKey,
  type Dataset,
  type Entry,
  type Status,
  type Pair,
} from './model.ts'
import type { Assignment, Fragment } from '../W05/topics.ts'
import week from './week.json'

export const live = location.protocol !== 'file:' && document.documentElement.dataset.source === 'api'
export const sources: Record<string, string> = {
  file_import: 'Импорт JSON',
  api_batch: 'Пакет API',
  banki_ru: 'Банки.ру',
  sravni_ru: 'Сравни.ру',
  app_store: 'App Store',
  google_play: 'Google Play',
}
export const topicNames = new Map(
  Object.entries({
    '100': 'Прочее',
    '101': 'Переводы',
    '102': 'Карты',
    '103': 'Оплата',
    '104': 'Банкоматы и наличные',
    '105': 'Кредиты и ипотека',
    '106': 'Счета и вклады',
    '107': 'Кешбэк и акции',
    '108': 'Приложение и сайт',
    '109': 'Обслуживание',
    '110': 'Страхование',
  }),
)
export function sample(): Dataset {
  const entries = week.rows.map(
    ([day, idx, pairs], i): Entry => ({
      id: 'sample-' + i,
      source: 'Демонабор',
      date: week.month + '-' + day,
      text: week.texts[Number(idx)],
      status: 'completed',
      pairs: Object.entries(pairs as Record<string, number>).map(([topic_id, n]) => ({
        topic_id,
        sentiment: tones[n],
      })),
    }),
  )
  return { names: topicNames, entries }
}
interface Job {
  job_id: string
  review_id: string
  status: Status
}
export class ReviewConflict extends Error {}
export async function request<T>(
  path: string,
  signal: AbortSignal,
  body?: object,
  method = 'POST',
): Promise<T> {
  const response = await sessionFetch('/api/v1/' + path, {
    signal,
    cache: 'no-store',
    ...(body && {
      method,
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }),
  })
  if (response.status === 409 && path === 'labeling-tasks')
    throw new ReviewConflict(
      'В источнике уже есть отзыв с этим external_id и другими данными. Исходная запись сохранена.',
    )
  if (response.status === 409 && path.startsWith('routing/topics/'))
    throw Error('Маршрут уже изменён в другой сессии. Ваши изменения не сохранены.')
  if (!response.ok) throw Error('Ошибка API (' + response.status + '). Проверьте подключение и данные.')
  return response.json()
}
const jobPath = (id: string) => 'jobs/' + encodeURIComponent(id) + '/'
export async function pages<T>(route: string, id: (row: T) => string, signal: AbortSignal) {
  const items: T[] = []
  let last = ''
  const seen = new Set<string>()
  for (;;) {
    const next = await request<T[]>(
      route + (route.includes('?') ? '&' : '?') + 'limit=500&after=' + encodeURIComponent(last),
      signal,
    )
    if (!Array.isArray(next)) throw Error('Неверный формат списка в API.')
    items.push(...next)
    if (next.length < 500) return items
    last = id(next.at(-1)!)
    if (!last || seen.has(last)) throw Error('Сервер повторил страницу.')
    seen.add(last)
  }
}
export async function fetchCases(signal: AbortSignal) {
  return pages<Case>('cases', (c) => c.case_id, signal)
}
export type Snapshot = Dataset & { unavailable?: Job[]; readAt?: number }
export async function fetchDataset(signal: AbortSignal, _retry?: Snapshot): Promise<Snapshot> {
  const [topics, rows] = await Promise.all([
    request<{ topic_id: string; name: string }[]>('routing/topics', signal),
    request<Entry[]>('panel/snapshot', signal),
  ])
  const entries = rows.map((row) => {
    if (
      !row.id ||
      !dateKey(row.date) ||
      !['queued', 'awaiting_topics', 'completed', 'failed'].includes(row.status)
    )
      throw Error('Ответ API содержит некорректное задание.')
    return { ...row, pairs: validatePairs(row.pairs) }
  })
  return { names: new Map(topics.map((t) => [t.topic_id, t.name])), entries, readAt: Date.now() }
}
export async function submit(entry: Entry, signal: AbortSignal) {
  const job = await request<Job>('labeling-tasks', signal, {
    review_id: entry.id,
    text: entry.text,
    source: entry.source,
    published_at: entry.publishedAt,
    rating: entry.rating,
  })
  if (job.review_id !== entry.id || job.job_id !== entry.id)
    throw Error('API вернул другой идентификатор.')
}
export async function evidence(id: string, signal: AbortSignal) {
  const path = jobPath(id)
  const [fragments, assignments] = await Promise.all([
    request<Fragment[]>(path + 'fragments', signal),
    request<Assignment[]>(path + 'assignments', signal),
  ])
  return { fragments, assignments }
}
export function nameOf(names: Map<string, string>, id: string) {
  return names.get(id) ?? 'Тема ' + id
}
export const asResult = (id: string, pairs: Pair[]) => ({ review_id: id, pairs })
