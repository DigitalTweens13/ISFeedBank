import { test } from 'node:test'
import assert from 'node:assert/strict'
import { closedCases, report } from '../src/report.ts'
const start = {
  direction: 'cards',
  created_at: '2026-12-17T22:00:00Z',
  first_reaction_at: '2026-12-18T02:30:00+03:00',
  closed_at: '2026-12-18T03:00:00+03:00',
}
test('Reports use close date, count only closed cases and exclude missing times from the mean', () => {
  const closed = closedCases([
    start,
    { ...start, first_reaction_at: null },
    { ...start, closed_at: null },
  ])
  assert.equal(closed.length, 2)
  assert.deepEqual(report(closed, '2026-12-18', '2026-12-18')[0], ['Карты', '2', '1,5'])
  assert.deepEqual(report(closed, '2026-12-17', '2026-12-17')[0], ['Карты', '0', 'Нет данных'])
})
test('Report rejects first reaction before creation', () => {
  assert.throws(() => closedCases([{ ...start, first_reaction_at: '2026-12-16T12:00Z' }]))
})

import { activity, caseBuckets, csv, processing } from '../src/report.ts'

test('Overdue counts use open cases only, independent of answered-case SLA', () => {
  const item = { ...start, first_reaction_at: null, due_at: '2026-12-17T22:30:00Z', closed_at: null }
  const data = activity([item, { ...item, closed_at: start.closed_at }, { ...item, due_at: null }])
  const { rows, total } = processing(data, '2026-12-17', '2026-12-18', Date.parse('2026-12-19T00:00Z'))
  assert.equal(total.sla, null)
  assert.equal(total.overdue, 1)
  assert.equal(rows.find((row) => row.id === 'cards').overdue, 1)
})

test('Creation and closure cohorts are independent. Unanswered cases are not successful reactions', () => {
  const received = {
    ...start,
    created_at: '2026-12-18T00:00:00Z',
    first_reaction_at: '2026-12-18T00:15:00Z',
    due_at: '2026-12-18T03:15:00+03:00',
    closed_at: null,
  }
  const data = activity([
    start,
    { ...start, first_reaction_at: null },
    received,
    { ...received, first_reaction_at: null },
    { ...received, due_at: null },
    { ...received, first_reaction_at: '2026-12-18T00:15:01Z' },
  ])
  const result = processing(data, '2026-12-18', '2026-12-18', Date.parse('2026-12-19T00:00Z'))
  assert.deepEqual(result.total, {
    received: 4,
    answered: 3,
    measured: 2,
    overdue: 1,
    onTime: 1,
    sla: 50,
    closed: 2,
    timed: 1,
    mean: 1.5,
  })
  assert.deepEqual(result.download.at(-1), ['Всего', 2, 1.5, 1, 4, 3, 2, 1, 50, 1])
  assert.equal(result.rows.length, 4)
  assert.equal(result.rows[1].sla, null)
  assert.equal(result.rows[1].mean, null)
  assert.equal(processing(data, '2026-12-19', '2026-12-20').days.length, 0)
})
test('Case chart preserves internal gaps and aggregates by calendar boundaries', () => {
  const days = [
    { date: '2026-11-30', received: 4, closed: 0 },
    { date: '2026-12-02', received: 1, closed: 2 },
  ]
  assert.deepEqual(caseBuckets(days, 'day')[1], {
    date: '2026-12-01',
    end: '2026-12-01',
    received: 0,
    closed: 0,
  })
  assert.deepEqual(caseBuckets(days, 'week'), [
    { date: '2026-11-30', end: '2026-12-02', received: 5, closed: 2 },
  ])
  assert.equal(caseBuckets(days, 'month').length, 2)
})
test('CSV preserves Russian decimals, escapes topic names and protects against spreadsheet formulas', () => {
  assert.equal(csv([['=x', 'Банк;"отделение"', 1.5]]), '\ufeff\'=x;"Банк;""отделение""";1,5')
})

test('On-time ratio excludes unanswered cases and separately counts only overdue open ones', () => {
  const row = {
    ...start,
    created_at: '2026-12-18T00:00:00Z',
    first_reaction_at: null,
    due_at: '2026-12-18T03:15:00+03:00',
    closed_at: null,
  }
  const data = activity([
    { ...row, first_reaction_at: '2026-12-18T00:12:00Z' },
    row,
    { ...row, due_at: null },
    { ...row, due_at: '2026-12-18T02:00:00Z' },
    { ...row, closed_at: '2026-12-18T00:45:00Z' },
  ])
  const at = (time) => processing(data, '2026-12-18', '2026-12-18', Date.parse(time))
  const { total, rows, download } = at('2026-12-18T01:00:00Z')
  assert.equal(total.measured, 1)
  assert.equal(total.sla, 100)
  assert.equal(total.overdue, 1)
  assert.equal(rows[0].overdue, 1)
  assert.equal(download.at(-1).at(-1), 1)
  assert.equal(at('2026-12-18T00:15:00Z').total.overdue, 0)
})
