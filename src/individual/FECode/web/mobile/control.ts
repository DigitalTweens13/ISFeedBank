import { directions, escalated, overdue, type Direction, type EventRecord, type Ticket } from './flow.ts'
import { isWaiting } from './owner.ts'

// The caller supplies one direction in deadline order. A missed deadline can
// precede the scheduler's escalation, and a past escalation survives a reaction.
export function controlSummary(ordered: Ticket[], now: number) {
  const waiting = ordered.filter(isWaiting)
  const active = waiting.filter(escalated)
  const answered = ordered.filter((c) => escalated(c) && !!c.first_reaction_at)
  const late = waiting.filter((c) => overdue(c, now))
  return { waiting, active, answered, late }
}

// Only the seeded demo accounts have a known human-readable title.
export function ownerLabel(id: string | null, direction: Direction) {
  if (!id) return 'Без владельца'
  return id === 'demo-' + direction ? 'Владелец направления «' + directions[direction] + '»' : id
}
export function eventReason(event: EventRecord, direction: Direction) {
  const id = 'demo-' + direction
  if (
    event.author_id === 'Система' &&
    event.from_status === 'new' &&
    event.to_status === 'new' &&
    event.reason === 'Назначен владелец ' + id
  )
    return 'Назначен владелец направления «' + directions[direction] + '»'
  return event.reason
}
