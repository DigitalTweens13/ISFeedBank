import { test } from 'node:test'
import assert from 'node:assert/strict'
import { caseRegistry, readSelection } from '../mobile/caseRegistry.ts'

const profile = { role: 'product_owner', owner: 'a', direction: 'cards' }
const head = { ...profile, role: 'head_of_direction' }
const now = Date.parse('2026-12-10T12:00Z')
const base = {
  direction: 'cards',
  owner_id: 'a',
  status: 'new',
  due_at: new Date(now).toISOString(),
  preview: 'Нет карты',
}
const items = [
  { ...base, case_id: 'ABC01' },
  { ...base, case_id: 'ABC02', owner_id: 'b', status: 'escalated', due_at: '2026-12-09T12:00Z' },
  {
    ...base,
    case_id: 'XYZ',
    status: 'in_progress',
    escalated_at: '2026-12-08T12:00Z',
    first_reaction_at: '2026-12-09T14:00Z',
    preview: 'Перевод',
  },
  { ...base, case_id: 'D', direction: 'mortgage', status: 'rejected' },
]
const registry = (selection = {}, term = '') => caseRegistry(items, profile, selection, term, false, now)
const ids = (result) => result.list.map((c) => c.case_id)

test('Only observed values in the direction are offered, including rows beyond page one', () => {
  const rows = [...Array(26).fill(items[0]), ...items.slice(1)]
  const result = caseRegistry(rows, profile, {}, '', false, now)
  assert.deepEqual(result.options.status, new Set(['new', 'escalated', 'in_progress']))
  assert.deepEqual(result.options.mine, new Set(['yes', 'other']))
  assert.equal(result.list.length, 28)
  assert.deepEqual(registry({ status: 'in_progress' }).options.focus, new Set(['answered']))
})
test('Every field respects the other selections and retains its own alternatives', () => {
  const result = registry({ flag: 'yes', status: 'in_progress' })
  assert.deepEqual(ids(result), ['XYZ'])
  assert.deepEqual(result.options.status, new Set(['escalated', 'in_progress']))
  assert.deepEqual(result.options.mine, new Set(['yes']))
  assert.deepEqual(registry({ mine: 'yes', focus: 'waiting' }).options.flag, new Set(['no']))
  assert.deepEqual(ids(registry({ focus: 'late', mine: 'yes' })), [])
  assert.deepEqual(ids(registry({ focus: 'late', mine: 'other' })), ['ABC02'])
})
test('Search narrows options by displayed number, preview or owner', () => {
  assert.deepEqual(ids(registry({}, ' № abc0… ')), ['ABC01', 'ABC02'])
  assert.deepEqual(registry({}, 'ПЕРЕВОД').options.status, new Set(['in_progress']))
  assert.deepEqual(ids(registry({}, 'b')), ['ABC02'])
  assert.equal(registry({}, 'пусто').options.status.size, 0)
})
test('History of escalation is preserved for the head even after the first reaction', () => {
  const query = readSelection(
    new URLSearchParams('mine=yes&flag=no&status=unknown&focus=answered'),
    false,
    true,
  )
  assert.deepEqual(query, { focus: 'answered' })
  const result = caseRegistry(items, head, query, '', true, now)
  assert.deepEqual(ids(result), ['XYZ'])
  assert.equal(result.options.flag.size, 0)
  assert.equal(result.options.mine.size, 0)
  assert.deepEqual(result.options.focus, new Set(['waiting', 'late', 'answered']))
})
test('Deadline boundary and a changed assignment are reflected on refresh', () => {
  const rows = [{ ...items[0], owner_id: null }]
  const result = caseRegistry(rows, profile, {}, '', false, now)
  assert.deepEqual(result.options.focus, new Set(['waiting']))
  assert.deepEqual(result.options.mine, new Set(['none']))
  assert.deepEqual(ids(caseRegistry(rows, profile, { focus: 'late' }, '', false, now + 1)), ['ABC01'])
})
test('Overview links work even after the last matching case changes status', () => {
  const query = readSelection(new URLSearchParams('mine=yes&status=active'), true, false)
  assert.deepEqual(ids(registry(query)), ['XYZ'])
  const updated = caseRegistry([{ ...items[2], status: 'closed' }], profile, query, '', false, now)
  assert.deepEqual(ids(updated), [])
  assert.deepEqual(updated.options.status, new Set(['closed']))
})

test('Assignment control depends on distinct owners in the full direction, before filtering', () => {
  const rows = [...Array(28).fill(items[0]), { ...items[3], owner_id: 'b' }]
  const single = caseRegistry(rows, profile, { mine: 'yes', focus: 'waiting' }, '', false, now)
  assert.equal(single.multipleOwners, false)
  assert.deepEqual(single.applied, { focus: 'waiting' })
  assert.equal(single.list.length, 28)
  const shared = caseRegistry([...rows, items[1]], profile, { mine: 'yes' }, '№ ABC01', false, now)
  assert.equal(shared.multipleOwners, true)
  assert.equal(shared.applied.mine, 'yes')
  assert.equal(shared.list.length, 28)
  assert.equal(caseRegistry(items, head, {}, '', false, now).multipleOwners, false)
})

test('Unassigned rows do not count as owners and personal overview links stay scoped', () => {
  const rows = [items[1], { ...items[0], owner_id: null }]
  const result = caseRegistry(rows, profile, { mine: 'yes' }, '', false, now)
  assert.equal(result.multipleOwners, false)
  assert.equal(result.applied.mine, 'yes')
  assert.deepEqual(ids(result), [])
})
