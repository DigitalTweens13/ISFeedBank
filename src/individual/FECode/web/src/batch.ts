import type {
  BatchReport,
  BatchStatusDto,
  ReviewBatch,
} from '../../../../../docs/packages/contracts/typescript/src/api.ts'
import { readBatch, type Entry } from './model.ts'

// Include the position so identical reviews in one source file remain distinct.
async function parseFile(json: unknown, demo: boolean) {
  if (
    !json ||
    typeof json !== 'object' ||
    !('reviews' in json) ||
    !Array.isArray(json.reviews) ||
    json.reviews.length > 1000 ||
    !json.reviews.some((row) => row?.external_id == null)
  )
    return inspectBatch(json, demo)
  const bytes = new TextEncoder().encode(JSON.stringify(json.reviews))
  const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes))
  const key = Array.from(digest, (n) => n.toString(16).padStart(2, '0')).join('')
  return inspectBatch(json, demo, key)
}
// A repeat import from the same source must reach the exact same API job.
export async function prepareBatch(json: unknown, demo: boolean) {
  if (!demo && (!json || typeof json !== 'object' || !('reviews' in json)))
    throw Error('Нужен объект с массивом reviews. Скачайте пример JSON.')
  const result = await parseFile(json, demo)
  if (!demo)
    await Promise.all(
      result.entries.map(async (row) => {
        const bytes = new TextEncoder().encode(JSON.stringify(['ISFeedBank', row.source, row.id]))
        const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)).slice(0, 16)
        digest[6] = (digest[6] & 15) | 128
        digest[8] = (digest[8] & 63) | 128
        const hex = Array.from(digest, (n) => n.toString(16).padStart(2, '0')).join('')
        row.externalId = row.id
        row.id = [
          hex.slice(0, 8),
          hex.slice(8, 12),
          hex.slice(12, 16),
          hex.slice(16, 20),
          hex.slice(20),
        ].join('-')
      }),
    )
  return result
}
export function inspectBatch(json: unknown, demo: boolean, batchKey?: string) {
  const wrapped = !!json && typeof json === 'object' && 'reviews' in json
  const list = wrapped ? json.reviews : json
  if (!Array.isArray(list) || list.length === 0 || list.length > 1000)
    throw Error('Пакет должен содержать от 1 до 1 000 отзывов.')
  const entries: Entry[] = [],
    errors: string[] = []
  const seen = new Set<string>()
  let generated = 0
  for (const [idx, item] of list.entries()) {
    try {
      if (!item || typeof item !== 'object') throw Error('Ожидается объект отзыва.')
      if (typeof item.text !== 'string' || !item.text.trim()) throw Error('Заполните text.')
      if (wrapped && (item.text.length < 5 || item.text.length > 20000))
        throw Error('Длина text должна быть от 5 до 20 000 символов.')
      if (
        (wrapped || item.rating !== undefined) &&
        (!Number.isInteger(item.rating) || item.rating < 1 || item.rating > 5)
      )
        throw Error('Оценка rating должна быть целым числом от 1 до 5.')
      if (
        wrapped &&
        (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d\d:\d\d)$/.test(item.published_at) ||
          !Number.isFinite(Date.parse(item.published_at)))
      )
        throw Error('Укажите published_at с датой, временем и часовым поясом.')
      if (item.source !== undefined && typeof item.source !== 'string')
        throw Error('Поле source должно быть строкой.')
      const automatic = wrapped && item.external_id == null
      if (automatic && !batchKey) throw Error('Для записи без external_id требуется подготовка пакета.')
      const review_id = automatic
        ? 'r' + (idx + 1) + '-' + batchKey
        : wrapped
          ? item.external_id
          : item.review_id
      const source = item.source || 'file_import'
      if (
        !demo &&
        !['banki_ru', 'sravni_ru', 'app_store', 'google_play', 'file_import', 'api_batch'].includes(
          source,
        )
      )
        throw Error('Неизвестный источник source. Для файла укажите file_import.')
      const key = JSON.stringify([source, review_id])
      if (seen.has(key)) throw Error('Повторяется идентификатор отзыва.')
      const [r] = readBatch(
        [
          {
            review_id,
            text: item.text,
            published_at: wrapped ? item.published_at.slice(0, 10) : item.published_at,
            pairs: item.pairs,
          },
        ],
        demo,
      )
      seen.add(key)
      if (automatic) generated++
      entries.push({
        ...r,
        automatic,
        publishedAt: item.published_at,
        source: demo ? 'Импорт JSON' : source,
        rating: item.rating,
        line: idx + 1,
      })
    } catch (e) {
      errors.push('Запись ' + (idx + 1) + '. ' + (e as Error).message.replace(/^Запись 1\. /, ''))
    }
  }
  return { entries, errors, generated }
}
export function asBatch(entries: Entry[]): ReviewBatch {
  const reviews = entries.map((row) => {
    if (!row.externalId || !row.publishedAt || !row.rating || !row.source)
      throw Error('Проверьте данные отзыва.')
    return {
      external_id: row.externalId,
      source: row.source,
      published_at: row.publishedAt,
      rating: row.rating,
      text: row.text,
    }
  })
  return { reviews }
}

const storageKey = 'isfeed.batch'
const isId = (id: unknown): id is string =>
  typeof id === 'string' && /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(id)

// Only an opaque ID survives reload. Never cache the file, status or authorization header.
export function lastBatch(): string {
  try {
    const id = sessionStorage.getItem(storageKey)
    if (isId(id)) return id
  } catch {
    // Storage can be disabled.
  }
  return ''
}

export function rememberBatch(id: string) {
  try {
    if (isId(id)) sessionStorage.setItem(storageKey, id)
    else sessionStorage.removeItem(storageKey)
  } catch {
    // Polling in memory remains available.
  }
}

export function confirmedBatch(report: BatchReport, count: number) {
  if (
    !isId(report.batch_id) ||
    report.accepted !== count ||
    report.rejected !== 0 ||
    report.markup_queued === false
  )
    throw Error('Сервер не подтвердил загрузку всего пакета. Повторите запрос.')
  return report.batch_id
}

export function checkedStatus(id: string, value: BatchStatusDto) {
  const { state, progress } = value
  if (
    value.batch_id !== id ||
    typeof state !== 'string' ||
    !Object.hasOwn(stageLabels, state) ||
    (progress != null && (!Number.isInteger(progress) || progress < 0 || progress > 100)) ||
    (state === 'done' && progress != null && progress !== 100)
  )
    throw Error('Проверьте ответ о состоянии пакета.')
  return value
}

export function pending({ state, progress }: BatchStatusDto) {
  return state !== 'done' && (state !== 'failed' || (progress != null && progress < 100))
}

export function batchStage(rows: Entry[], expected: number) {
  if (rows.some((r) => r.status === 'failed')) return 'failed'
  if (!expected || rows.length < expected) return 'received'
  if (rows.every((r) => r.status === 'completed')) return 'done'
  if (rows.some((r) => r.status === 'awaiting_topics' || r.status === 'completed')) return 'labeling'
  return 'queued'
}
export const stageLabels = {
  received: 'Принято',
  queued: 'В очереди',
  labeling: 'Выполняется разметка',
  done: 'Обработка завершена',
  failed: 'Ошибка обработки',
}
