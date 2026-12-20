import { demoTopic, directionIds, type Route, type Ticket, type Direction } from '../mobile/flow.ts'
import { topicNames, pages, request } from './source.ts'
import type { Entry } from './model.ts'

export function routesDemo(): Route[] {
  return [...topicNames].map(([topic_id, name]) => {
    const direction = directionIds.find((d) => demoTopic[d] === topic_id) ?? null
    return {
      topic_id,
      name,
      direction,
      allowed_direction: direction,
      auto_create_case: !!direction,
      reaction_hours: 24,
      owner_id: direction ? 'demo-' + direction : null,
    }
  })
}
export function register(items: Ticket[], entries: Entry[], routes: Route[], now = Date.now()) {
  const ids = new Set(items.map((t) => t.case_id))
  const created: Ticket[] = []
  const created_at = new Date(now).toISOString()
  for (const entry of entries) {
    for (const pair of entry.pairs) {
      if (pair.sentiment !== 'negative') continue
      const r = routes.find((item) => item.topic_id === pair.topic_id)
      if (!r?.direction || !r.auto_create_case || !r.owner_id) continue
      const case_id = entry.id + ' · ' + pair.topic_id
      if (ids.has(case_id)) continue
      ids.add(case_id)
      created.push({
        case_id,
        direction: r.direction,
        topic_id: pair.topic_id,
        owner_id: r.owner_id,
        status: 'new',
        created_at,
        due_at: new Date(now + r.reaction_hours * 3600000).toISOString(),
        first_reaction_at: null,
        closed_at: null,
        escalated_at: null,
        review_text: entry.text,
        version: 1,
        history: [{ at: created_at, to_status: 'new', author_id: 'Система' }],
      })
    }
  }
  return [...created, ...items]
}
export const readRoutes = (signal: AbortSignal) => request<Route[]>('routing/topics', signal)
export const readTickets = (direction: Direction, signal: AbortSignal) =>
  pages<Ticket>('cases?direction=' + direction, (c) => c.case_id, signal)
export const readDetail = (id: string, signal: AbortSignal) =>
  request<Ticket>('cases/' + encodeURIComponent(id), signal)
export function saveRoute(next: Route, expected: Route, signal: AbortSignal) {
  const { direction, auto_create_case, reaction_hours, owner_id } = next
  return request<Route>(
    'routing/topics/' + encodeURIComponent(next.topic_id),
    signal,
    { direction, auto_create_case, reaction_hours, owner_id, expected },
    'PUT',
  )
}
