import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  makeCommand,
  applyDemo,
  exampleTickets,
  parallelUpdate,
  filterTickets,
  overdue,
  escalated,
  validateRoute,
} from '../mobile/flow.ts'
import {
  asBatch,
  confirmedBatch,
  checkedStatus,
  pending,
  prepareBatch,
  inspectBatch,
  batchStage,
} from '../src/batch.ts'
const owner = { direction: 'cards', owner: 'demo-cards', role: 'product_owner' }
const head = { ...owner, role: 'head_of_direction' }
const entries = exampleTickets(Date.parse('2026-12-19T10:00:00Z'))
const [a, b] = entries
test('W06/M01 scope, status and historical escalation apply together', () => {
  const rows = filterTickets(entries, head, 'in_progress', 'yes')
  assert.equal(rows.length, 1)
  assert.equal(rows[0].direction, head.direction)
  assert.equal(filterTickets(entries, owner, '', 'yes').length, 2)
})
test('W07/M02 owner only, no overwrite after concurrent change', () => {
  const cmd = makeCommand(a, 'in_progress', 'Причина из очереди')
  for (const user of [head, { ...owner, direction: 'branches' }, { ...owner, owner: 'someone' }]) {
    assert.equal(applyDemo(entries, user, cmd).code, 403)
  }
  const latest = parallelUpdate(entries, owner, a)
  const conflict = applyDemo(latest, owner, cmd)
  assert.equal(conflict.code, 409)
  assert.equal(conflict.items[0].history.length, 2)
  assert.doesNotMatch(JSON.stringify(conflict.items), /Причина из очереди/)
  assert.equal(a.first_reaction_at, null)
})
test('W07 first reaction is stable after closing and escalation remains visible', () => {
  const at = '2026-12-19T10:00:00Z'
  const first = applyDemo(entries, owner, makeCommand(b, 'in_progress', ''), at)
  const item = first.items[1]
  assert.ok(escalated(item))
  assert.equal(overdue(item), false)
  assert.equal(applyDemo(first.items, owner, makeCommand(item, 'rejected', '')).code, 422)
  const closed = applyDemo(first.items, owner, makeCommand(item, 'closed', ''), '2026-12-19T10:07:00Z')
    .items[1]
  assert.equal(closed.first_reaction_at, at)
  assert.ok(escalated(closed))
  assert.ok(closed.closed_at)
})
test('W08 validates owner, topic and deadline before saving', () => {
  const valid = {
    direction: 'cards',
    allowed_direction: 'cards',
    topic_id: 'from-api',
    owner_id: 'owner',
    reaction_hours: 4,
  }
  assert.equal(validateRoute(valid), '')
  for (const bad of [
    { reaction_hours: 0 },
    { owner_id: ' ' },
    { direction: 'branches' },
    { reaction_hours: 100000000000 },
    { reaction_hours: 1.5 },
  ])
    assert.ok(validateRoute({ ...valid, ...bad }))
})
test('W02 partial validation and duplicate IDs', () => {
  const row = {
    external_id: 'one',
    published_at: '2026-12-19T18:00:00Z',
    rating: 5,
    text: 'Быстро привезли карту.',
  }
  const batch = inspectBatch({ reviews: [row, { ...row, text: undefined }, row] }, false)
  assert.equal(batch.entries.length, 1)
  assert.match(batch.errors[0], /Запись 2.*text/)
  assert.match(batch.errors[1], /Запись 3.*идентификатор/)
  assert.throws(() => inspectBatch({ reviews: new Array(1001).fill(row) }, false))
})
test('W02 status reflects actual tasks without manufactured progress', () => {
  assert.equal(batchStage([], 1), 'received')
  for (const [status, label] of [
    ['queued', 'queued'],
    ['awaiting_topics', 'labeling'],
    ['completed', 'done'],
    ['failed', 'failed'],
  ])
    assert.equal(batchStage([{ status }], 1), label)
  assert.equal(batchStage([{ status: 'completed' }, { status: 'queued' }], 2), 'labeling')
})

test('W02 repeated file keeps IDs, duplicate rows remain separate, explicit ID wins', async () => {
  const row = { published_at: '2026-12-19T18:00:00Z', rating: 5, text: 'Быстро привезли карту.' }
  const payload = { reviews: [row, row, { ...row, external_id: 'one' }] }
  const first = await prepareBatch(payload, false)
  assert.equal(first.generated, 2)
  assert.equal(first.entries.length, 3)
  assert.notEqual(first.entries[0].id, first.entries[1].id)
  assert.equal(first.entries[2].externalId, 'one')
  assert.match(first.entries[2].id, /^[a-f0-9-]{36}$/)
  assert.equal(
    first.entries[2].id,
    (await prepareBatch({ reviews: [payload.reviews[2]] }, false)).entries[0].id,
  )
  assert.deepEqual(await prepareBatch(JSON.parse(JSON.stringify(payload)), false), first)
})

test('W06 and M01 keep newer versions and cache only complete detail', async () => {
  const { mergeDetail, mergeList, hasDetail } = await import('../mobile/flow.ts')
  const { review_text, history, ...summary } = a
  const other = { ...summary, case_id: 'other', direction: 'mortgage' }
  const full = {
    ...summary,
    review_text: 'Текст',
    history: [],
    version: summary.version + 1,
    status: 'in_progress',
  }
  assert.equal(hasDetail(summary), false)
  assert.equal(hasDetail({ ...summary, review_text: 'Текст' }), false)
  const loaded = mergeDetail([summary, other], full)
  assert.equal(hasDetail(loaded[0]), true)
  assert.deepEqual(mergeDetail(loaded, summary), loaded)
  assert.deepEqual(mergeList(loaded, 'cards', [summary]), [other, full])
  assert.deepEqual(mergeList(loaded, 'cards', [{ ...summary, version: full.version }]), [other, full])
  const refreshed = mergeList(loaded, 'cards', [{ ...summary, version: full.version + 1 }])
  assert.equal(hasDetail(refreshed[1]), false)
})

test('W02 retries the same whole package without exposing UI fields', async () => {
  const row = { published_at: '2026-12-19T18:00:00Z', rating: 5, text: 'Быстро привезли карту.' }
  const raw = { reviews: [row, { ...row, external_id: 'two' }] }
  const prepared = await prepareBatch(raw, false)
  const body = asBatch(prepared.entries)
  assert.deepEqual(body.reviews[0], {
    ...row,
    source: 'file_import',
    external_id: prepared.entries[0].externalId,
  })
  assert.deepEqual(body, asBatch((await prepareBatch(raw, false)).entries))
  assert.equal(body.reviews[1].external_id, 'two')
})

test('W02 accepts only complete receipts and the state of this batch', () => {
  const batch_id = crypto.randomUUID()
  const receipt = { batch_id, accepted: 2, rejected: 0, markup_queued: true }
  assert.equal(confirmedBatch(receipt, 2), batch_id)
  assert.throws(() => confirmedBatch({ ...receipt, accepted: 1, rejected: 1 }, 2))
  assert.throws(() => confirmedBatch({ ...receipt, batch_id: 'not-an-id' }, 2))
  const status = { batch_id, state: 'failed', progress: 100 }
  assert.equal(checkedStatus(batch_id, status).state, 'failed')
  assert.equal(pending(status), false)
  assert.equal(pending({ ...status, progress: 80 }), true)
  assert.throws(() => checkedStatus(crypto.randomUUID(), status))
  assert.throws(() => checkedStatus(batch_id, { ...status, progress: 101 }))
  assert.throws(() => checkedStatus(batch_id, { ...status, state: 'unknown' }))
  assert.throws(() => checkedStatus(batch_id, { ...status, state: 'done', progress: 99 }))
})
