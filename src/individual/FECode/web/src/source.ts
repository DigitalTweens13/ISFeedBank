import type {
  BatchReport,
  BatchStatusDto,
  Evidence,
  Job,
} from '../../../../../docs/packages/contracts/typescript/src/api.ts'
import { asBatch, checkedStatus, confirmedBatch } from './batch.ts'
import { sessionFetch } from '../mobile/session.ts'
import type { Case } from './report.ts'
import { tones, validatePairs, dateKey, type Dataset, type Entry, type Pair } from './model.ts'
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
export class ReviewConflict extends Error {
  index: number
  constructor(index: number) {
    super('В источнике уже есть отзыв с этим external_id и другими данными. Пакет отклонён целиком.')
    this.index = index
  }
}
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
  if (path === 'feedback/batches') {
    if (response.status === 413) throw Error('Файл слишком большой. Разделите его на несколько пакетов.')
    if (response.status === 422) {
      const { detail } = await response.json()
      const issue = Array.isArray(detail) && detail[0]
      const index = Number(issue?.loc?.[2])
      if (issue?.type === 'review_conflict' && Number.isInteger(index) && index >= 0)
        throw new ReviewConflict(index)
      throw Error('Пакет отклонён. Проверьте поля и идентификаторы отзывов.')
    }
    if (response.ok && response.status !== 202) throw Error('Сервер не подтвердил приём пакета.')
  }
  if (response.status === 409 && path.startsWith('routing/topics/'))
    throw Error('Маршрут уже изменён в другой сессии. Ваши изменения не сохранены.')
  if (!response.ok) throw Error('Ошибка API (' + response.status + '). Проверьте подключение и данные.')
  return response.json()
}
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
export async function submitBatch(entries: Entry[], signal: AbortSignal) {
  const report = await request<BatchReport>('feedback/batches', signal, asBatch(entries))
  return confirmedBatch(report, entries.length)
}

export async function readBatchStatus(id: string, signal: AbortSignal) {
  const reply = await request<BatchStatusDto>(`review-batches/${encodeURIComponent(id)}`, signal)
  return checkedStatus(id, reply)
}

export function evidence(id: string, signal: AbortSignal) {
  return request<Evidence>(`panel/evidence/${encodeURIComponent(id)}`, signal)
}
export function nameOf(names: Map<string, string>, id: string) {
  return names.get(id) ?? 'Тема ' + id
}
export const asResult = (id: string, pairs: Pair[]) => ({ review_id: id, pairs })
