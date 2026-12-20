import { test } from 'node:test'
import assert from 'node:assert/strict'
import { confirmedBatch, checkedStatus } from '../src/batch.ts'

test('W02 accepts only complete receipts and the state of this batch', () => {
  const batch_id = crypto.randomUUID()
  const receipt = { batch_id, accepted: 2, rejected: 0, markup_queued: true }
  assert.equal(confirmedBatch(receipt, 2), batch_id)
  assert.throws(() => confirmedBatch({ ...receipt, accepted: 1, rejected: 1 }, 2))
  assert.throws(() => confirmedBatch({ ...receipt, batch_id: 'not-an-id' }, 2))
  const status = { batch_id, state: 'failed', progress: 100 }
  assert.equal(checkedStatus(batch_id, status).state, 'failed')
  assert.throws(() => checkedStatus(crypto.randomUUID(), status))
  assert.throws(() => checkedStatus(batch_id, { ...status, progress: 101 }))
  assert.throws(() => checkedStatus(batch_id, { ...status, state: 'unknown' }))
  assert.throws(() => checkedStatus(batch_id, { ...status, state: 'done', progress: 99 }))
})
