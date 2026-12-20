import { test } from 'node:test'
import assert from 'node:assert/strict'
import { ownerQueue, remaining, reviewExcerpt, isWaiting } from '../mobile/owner.ts'
const owner = { role: 'product_owner', direction: 'cards', owner: 'owner' }
const item = {
  case_id: 'a',
  status: 'new',
  direction: 'cards',
  owner_id: 'owner',
  due_at: '2026-12-21T09:00Z',
  created_at: '2026-12-20T09:00Z',
  first_reaction_at: null,
}
const early = { ...item, case_id: 'x', due_at: '2026-12-21T04:00Z', created_at: '2026-12-20T04:00Z' }
const started = { ...early, case_id: 'b', status: 'in_progress', first_reaction_at: '2026-12-20T06:00Z' }
test('Owner queue prioritises running deadlines across pages, keeps other directions out and never mutates the snapshot', () => {
  const rows = [
    started,
    item,
    { ...item, case_id: 'pending', due_at: null, owner_id: null },
    { ...early, direction: 'mortgage' },
    early,
  ]
  assert.deepEqual(
    ownerQueue(rows, owner, 'urgent').map((r) => r.case_id),
    ['x', 'a', 'pending', 'b'],
  )
  assert.equal(rows[0], started)
  assert.deepEqual(ownerQueue([item, early], owner, 'newest'), [item, early])
  assert.deepEqual(ownerQueue([item, early], owner, 'oldest'), [early, item])
})
test('Escalation does not stop the clock. A confirmed first reaction stops it even after escalation', () => {
  const now = Date.parse(item.due_at)
  assert.equal(remaining(item, now - 3780000), 'Осталось 1 ч 3 мин')
  assert.equal(remaining(item, now), 'Осталось < 1 мин')
  assert.equal(remaining({ ...item, status: 'escalated' }, now + 1), 'Просрочено на < 1 мин')
  assert.equal(remaining({ ...started, escalated_at: early.due_at }, now), null)
  assert.equal(remaining({ ...item, due_at: null }, now), null)
  assert.equal(isWaiting({ ...item, status: 'closed' }), false)
})
test('Long review keeps the exact selected fragment and supports a safe fallback when masking differs', () => {
  const fragment = 'Карта не пришла в срок.'
  const text = 'Операции по счёту. '.repeat(60) + fragment + ' Подробности. '.repeat(50)
  const { at, start, end, length } = reviewExcerpt(text, fragment)
  assert.ok(start > 0 && start <= at && end < text.length && end >= at + length)
  assert.equal(text.slice(at, at + length), fragment)
  assert.equal(reviewExcerpt(text, 'Карта 12345 не пришла').at, -1)
  assert.equal(reviewExcerpt(fragment, fragment).at, -1)
})

test('After taking an item, the next waiting case becomes first and the same ID remains accessible', () => {
  const list = [early, item]
  assert.equal(ownerQueue(list, owner, 'urgent')[0].case_id, early.case_id)
  const changed = { ...early, status: 'in_progress', first_reaction_at: early.created_at }
  const ordered = ownerQueue([changed, item], owner, 'urgent')
  assert.equal(ordered[0].case_id, item.case_id)
  assert.equal(ordered.find((r) => r.case_id === early.case_id).status, 'in_progress')
})

import { ownerInbox } from '../mobile/ownerInbox.ts'

test('Personal mobile queue is bounded even when the earliest deadline is at the end of the registry', () => {
  const rows = Array.from({ length: 6149 }, (_, i) => ({ ...item, case_id: String(i) }))
  rows.push(
    { ...early, status: 'escalated' },
    { ...early, case_id: 'someone', owner_id: 'b' },
    { ...early, case_id: 'other', direction: 'mortgage' },
    { ...early, case_id: 'unassigned', owner_id: null },
  )
  const inbox = ownerInbox(rows, owner, new Set())
  assert.equal(inbox.total, 6150)
  assert.deepEqual(
    inbox.next.map((c) => c.case_id),
    ['x', '0', '1'],
  )
  assert.equal(ownerInbox(rows, { ...owner, role: 'head_of_direction' }, new Set()).next.length, 0)
})
test('Mobile queue keeps unsent changes separate, advances on confirmation and excludes closed items', () => {
  const pending = ownerInbox([early, item, started], owner, new Set(['x']))
  assert.deepEqual(pending.pending, [early])
  assert.deepEqual(pending.next, [item])
  const reviewed = { ...started, case_id: 'review', status: 'on_review' }
  const closed = { ...started, case_id: 'done', status: 'closed' }
  const taken = { ...started, case_id: early.case_id }
  const after = ownerInbox([taken, item, started, reviewed, closed], owner, new Set())
  assert.deepEqual(after.started, { in_progress: 2, on_review: 1 })
  assert.deepEqual(after.next, [item])
  assert.equal(after.pending.length, 0)
  const done = ownerInbox([closed], owner, new Set())
  assert.deepEqual(done.next, [])
  assert.equal(done.total, 0)
})
