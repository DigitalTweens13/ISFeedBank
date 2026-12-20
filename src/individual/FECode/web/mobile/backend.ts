import { sessionFetch } from './session'
declare const process: { env: { EXPO_PUBLIC_ISFEED_API?: string } }
import { type Direction, type Ticket, stateIds } from './flow'
const base = process.env.EXPO_PUBLIC_ISFEED_API?.replace(/\/$/, '')
export const api =
  base ||
  (typeof document !== 'undefined' && document.documentElement.dataset.source === 'api' ? '/api/v1' : '')
async function read<T>(path: string, signal: AbortSignal): Promise<T> {
  const response = await sessionFetch(api + '/cases' + path, {
    signal,
    headers: { Accept: 'application/json' },
  })
  if (!response.ok) throw Error('Не удалось получить обращения. HTTP ' + response.status)
  return response.json()
}
export async function listCases(direction: Direction, signal: AbortSignal) {
  let cursor = ''
  const items: Ticket[] = [],
    seen = new Set<string>()
  for (;;) {
    const rows = await read<Ticket[]>(
      '?direction=' + direction + '&limit=500&after=' + encodeURIComponent(cursor),
      signal,
    )
    if (!Array.isArray(rows)) throw Error('Неверный формат списка обращений.')
    for (const c of rows) {
      if (!c.case_id || c.direction !== direction || seen.has(c.case_id) || !stateIds.includes(c.status))
        throw Error('Проверьте направление и формат ответа.')
      seen.add(c.case_id)
      items.push(c)
    }
    if (rows.length < 500) return items
    cursor = rows[rows.length - 1].case_id
  }
}
export async function getCase(id: string, direction: Direction, signal: AbortSignal) {
  const row = await read<Ticket>('/' + encodeURIComponent(id), signal)
  if (row.direction !== direction || row.case_id !== id || !stateIds.includes(row.status))
    throw Error('Карточка недоступна.')
  return row
}

import type { Command, Profile } from './flow'
import { resultMessage } from './flow'

export type Queued = Command & { actor: Profile; delivery?: 'uncertain' | 'retry' }
export const uncertainMessage = 'Отправка не подтверждена. Проверьте статус перед повтором.'
export class RejectedChange extends Error {}

export async function saveStatus(cmd: Queued) {
  const c = new AbortController()
  const timer = setTimeout(() => c.abort(), 15000)
  try {
    return await sendStatus(cmd, c.signal)
  } finally {
    clearTimeout(timer)
  }
}

async function sendStatus(cmd: Queued, signal: AbortSignal) {
  const { caseId, actor: profile, delivery, ...change } = cmd
  if (delivery === 'retry') {
    // A previous PATCH may have committed even if its response was lost.
    const row = await getCase(caseId, profile.direction, signal)
    if (row.version !== cmd.expected_version) {
      return {
        row,
        saved: false,
        message:
          row.status === cmd.to_status
            ? 'Нужный статус уже установлен. Повтор не отправлен. Проверьте историю.'
            : resultMessage(409),
      }
    }
  }
  const response = await sessionFetch(api + '/cases/' + encodeURIComponent(caseId) + '/status', {
    method: 'PATCH',
    signal,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...change, ...profile }),
  })
  if (response.status === 409) {
    const row = await getCase(caseId, profile.direction, signal)
    return {
      row,
      saved: false,
      message: resultMessage(409) + (cmd.reason ? ' Причина сохранена в черновике.' : ''),
    }
  }
  if (!response.ok) {
    if ([400, 403, 404, 422].includes(response.status))
      throw new RejectedChange(resultMessage(response.status))
    throw Error(uncertainMessage)
  }
  const row: Ticket = await response.json()
  if (row.case_id !== caseId || row.direction !== profile.direction) throw Error('Проверьте карточку.')
  return { row, saved: true, message: 'Статус изменён.' }
}
