import test from 'node:test'
import assert from 'node:assert/strict'
import { controlSummary, eventReason, ownerLabel } from '../mobile/control.ts'
import { caseRegistry } from '../mobile/caseRegistry.ts'
import { ownerQueue } from '../mobile/owner.ts'
import { canWrite } from '../mobile/flow.ts'

const profile = { role: 'head_of_direction', direction: 'cards', owner: '' }
const now = Date.parse('2026-12-20T12:00Z')
const time = (h) => new Date(now + h * 3600000).toISOString()
const ticket = (case_id, due, props = {}) => ({
  case_id,
  created_at: time(due - 24),
  due_at: time(due),
  owner_id: 'demo-cards',
  direction: 'cards',
  status: 'new',
  first_reaction_at: null,
  escalated_at: null,
  ...props,
})
const cases = [
  ticket('closed', -10, { status: 'closed', first_reaction_at: time(-9), escalated_at: time(-9.5) }),
  ticket('work', -8, { status: 'in_progress', first_reaction_at: time(-7), escalated: true }),
  ticket('foreign', -7, { direction: 'branches', owner_id: 'demo-branches' }),
  ticket('later', 4),
  ticket('active', -3, { status: 'escalated' }),
  ticket('due', 0),
  ticket('late', -5, { owner_id: 'other' }),
]
const ids = (items) => items.map((c) => c.case_id)
const queue = ownerQueue(cases, profile, 'urgent')
const summary = controlSummary(queue, now)
test('Head sees missed deadlines before escalation, never promotes historical escalations', () => {
  assert.deepEqual(ids(summary.waiting), ['late', 'active', 'due', 'later'])
  assert.deepEqual(ids(summary.late), ['late', 'active'])
  assert.deepEqual(ids(summary.active), ['active'])
  assert.deepEqual(ids(summary.answered), ['work', 'closed'])
  assert.equal(queue.length, 6)
  assert.equal(
    queue.some((c) => canWrite(c, profile)),
    false,
  )
  assert.deepEqual(ids(controlSummary(queue, now + 1).late), ['late', 'active', 'due'])
})
test('Control links and registry agree on both clients and exclude other directions', () => {
  for (const [key, focus, raised] of [
    ['waiting', 'waiting', false],
    ['late', 'late', false],
    ['active', 'waiting', true],
    ['answered', 'answered', true],
  ]) {
    const web = caseRegistry(queue, profile, { focus }, '', raised, now)
    const mobile = caseRegistry(
      queue,
      profile,
      raised ? { focus, flag: 'yes' } : { focus },
      '',
      false,
      now,
    )
    assert.deepEqual(ids(web.list), ids(summary[key]))
    assert.deepEqual(ids(mobile.list), ids(summary[key]))
  }
  assert.equal(ownerQueue(cases, profile, 'newest')[0].case_id, 'later')
  assert.equal(ownerQueue(cases, profile, 'oldest')[0].case_id, 'closed')
})
test('First reaction ends active escalation but preserves its history', () => {
  const raised = ticket('case', -2, { escalated_at: time(-1), status: 'escalated' })
  const reacted = { ...raised, first_reaction_at: time(0), status: 'in_progress' }
  const after = controlSummary([reacted], now)
  assert.deepEqual(after, { waiting: [], active: [], late: [], answered: [reacted] })
})
test('Only known demo labels and system assignments are translated, real IDs and comments survive', () => {
  const title = 'Владелец направления «Карты»'
  assert.equal(ownerLabel('demo-cards', 'cards'), title)
  assert.equal(ownerLabel('other', 'cards'), 'other')
  assert.equal(ownerLabel(null, 'cards'), 'Без владельца')
  const event = {
    from_status: 'new',
    to_status: 'new',
    author_id: 'Система',
    reason: 'Назначен владелец demo-cards',
  }
  assert.equal(eventReason(event, 'cards'), 'Назначен владелец направления «Карты»')
  assert.equal(eventReason({ ...event, author_id: 'other' }, 'cards'), event.reason)
  assert.equal(caseRegistry(cases, profile, {}, title, false, now).list.length, 5)
  assert.deepEqual(ids(caseRegistry(cases, profile, {}, 'other', false, now).list), ['late'])
})
