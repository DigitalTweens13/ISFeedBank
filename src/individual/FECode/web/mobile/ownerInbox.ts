import { canWrite, type Profile, type Ticket } from './flow.ts'
import { ownerQueue, isWaiting } from './owner.ts'

// The short list is personal. A pending command must remain reachable even
// when a more urgent case arrives or the server has already moved the case.
export function ownerInbox(items: Ticket[], profile: Profile, pendingIds: ReadonlySet<string>) {
  const pending: Ticket[] = []
  const waiting: Ticket[] = []
  const started = { in_progress: 0, on_review: 0 }
  for (const row of items) {
    if (row.direction !== profile.direction) continue
    if (pendingIds.has(row.case_id)) {
      pending.push(row)
      continue
    }
    if (!canWrite(row, profile)) continue
    if (isWaiting(row)) waiting.push(row)
    else if (row.status === 'in_progress' || row.status === 'on_review') started[row.status]++
  }
  return {
    pending,
    started,
    total: waiting.length,
    next: ownerQueue(waiting, profile, 'urgent').slice(0, 3),
  }
}
