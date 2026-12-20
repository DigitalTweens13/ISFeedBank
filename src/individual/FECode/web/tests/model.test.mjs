import { test } from 'node:test'
import assert from 'node:assert/strict'
import { summarize, readBatch, latest, shift, duration, validatePairs } from '../src/model.ts'
const dates = { from: '2026-12-13', to: '2026-12-14', topic: '' }
const item = (id, date, pairs, status = 'completed') => ({ id, date, text: 'Тест', status, pairs })
const a = { topic_id: '101', sentiment: 'positive' }
const b = { topic_id: '104', sentiment: 'negative' }
test('PB-05 A. Two topics count once per review', () => {
  const rows = [item('one', dates.from, [a]), item('two', dates.to, [a, b])]
  const result = summarize(rows, dates)
  assert.equal(result.total.reviews, 2)
  assert.equal(result.ratings, 3)
  assert.deepEqual(
    result.days.map((d) => [d.positive, d.negative]),
    [
      [1, 0],
      [1, 1],
    ],
  )
  const bank = summarize(rows, { ...dates, topic: '104' })
  assert.equal(bank.total.reviews, 1)
  assert.equal(bank.total.positive, 0)
  assert.equal(bank.list[0].pairs.length, 2)
})
test('PB-05 B. Daily change within one topic', () => {
  const result = summarize(
    [item('1', dates.from, [a]), item('2', dates.to, [{ ...a, sentiment: 'negative' }])],
    dates,
  )
  assert.deepEqual(
    result.days.map((d) => [d.positive, d.negative]),
    [
      [1, 0],
      [0, 1],
    ],
  )
  assert.throws(() => validatePairs([a, a]))
})
test('Incomplete reviews and reviews without a topic', () => {
  const r = summarize(
    [item('0', dates.from, []), item('1', dates.from, [], 'queued'), item('2', dates.to, [], 'failed')],
    dates,
  )
  assert.deepEqual([r.total.reviews, r.ratings, r.failed, r.pending], [1, 0, 1, 1])
})
test('Date boundaries and invalid dates', () => {
  assert.equal(shift('2024-03-01', -1), '2024-02-29')
  assert.equal(duration('2026-12-31', '2027-01-01'), 2)
  assert.equal(latest([item('1', dates.to, [])]).from, '2026-12-08')
  assert.throws(() => summarize([], { ...dates, from: '2026-13-05' }))
  assert.throws(() => summarize([], { ...dates, from: '2026-12-15' }))
})
test('Validate input before import', () => {
  const row = { review_id: '1', published_at: dates.to, text: 'ok', pairs: [a] }
  assert.throws(() => readBatch([row, row], true))
  assert.throws(() => readBatch([{ ...row, published_at: '2026-02-31' }], true))
  assert.throws(() => readBatch([{ ...row, pairs: [{ ...a, sentiment: 'wrong' }] }], true))
  assert.equal(readBatch([row], true)[0].pairs[0].sentiment, 'positive')
  assert.deepEqual(readBatch([row], false)[0].pairs, [])
})
