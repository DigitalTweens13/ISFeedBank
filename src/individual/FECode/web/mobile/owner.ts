import { type Profile, type Ticket } from './flow.ts'

export const orderOptions = {
  urgent: 'Сначала срочные',
  newest: 'Сначала новые',
  oldest: 'Сначала старые',
} as const
export type Order = keyof typeof orderOptions
export function isWaiting(c: Ticket) {
  return !c.first_reaction_at && (c.status === 'new' || c.status === 'escalated')
}

// The overview and every page of the registry share the same ordering.
// Compare only running deadlines. An old deadline on a completed case is historical.
export function ownerQueue(items: Ticket[], profile: Profile, order: Order) {
  return items
    .filter((c) => c.direction === profile.direction)
    .map((c) => {
      const group = isWaiting(c) ? 0 : c.status === 'in_progress' || c.status === 'on_review' ? 1 : 2
      const deadline = group === 0 && c.due_at ? Date.parse(c.due_at) : Infinity
      return { c, group, deadline, created: Date.parse(c.created_at) }
    })
    .sort((a, b) => {
      const byId = a.c.case_id.localeCompare(b.c.case_id)
      if (order !== 'urgent')
        return (order === 'newest' ? b.created - a.created : a.created - b.created) || byId
      return (
        a.group - b.group ||
        a.deadline - b.deadline ||
        (a.group === 0 ? a.created - b.created : b.created - a.created) ||
        byId
      )
    })
    .map((row) => row.c)
}

export function remaining(c: Ticket, now: number) {
  if (!isWaiting(c) || !c.due_at) return null
  const diff = Date.parse(c.due_at) - now
  if (!Number.isFinite(diff)) return null
  const minutes = Math.floor(Math.abs(diff) / 60000)
  const hours = Math.floor(minutes / 60)
  const time =
    minutes === 0
      ? '< 1 мин'
      : [hours ? hours + ' ч' : '', minutes % 60 ? (minutes % 60) + ' мин' : '']
          .filter(Boolean)
          .join(' ')
  return (diff < 0 ? 'Просрочено на ' : 'Осталось ') + time
}

// A preview can be truncated or masked differently. Only mark an exact match.
export function reviewExcerpt(text: string, preview?: string) {
  const fragment = preview?.trim()
  const at = fragment && fragment.length >= 5 && fragment !== text.trim() ? text.indexOf(fragment) : -1
  const length = at < 0 ? 0 : fragment!.length
  if (text.length <= 520) return { at, length, start: 0, end: text.length }
  // Keep the matched passage intact and avoid cutting through words.
  let start = Math.min(Math.max(0, at - 100), text.length - 460)
  if (start > 0) {
    const sentence = text.slice(start, at).search(/[.!?]\s+/)
    const word = text.slice(start, at).search(/\s/)
    if (sentence >= 0) start += sentence + 2
    else if (word >= 0) start += word + 1
  }
  let end = Math.min(text.length, Math.max(at + length, start + 460))
  if (end < text.length) {
    const tail = text.slice(Math.max(at + length, end - 105), end)
    const cut = Math.max(tail.lastIndexOf('. '), tail.lastIndexOf('! '), tail.lastIndexOf('? '))
    const space = tail.lastIndexOf(' ')
    if (cut >= 0) end -= tail.length - cut - 1
    else if (space >= 0) end -= tail.length - space
  }
  return { at, length, start, end }
}
