import test from 'node:test'
import assert from 'node:assert/strict'
import { summarize, shift, duration } from '../src/model.ts'
import { resolveRange, dataRange, presets, validRange, groupDays, unitFor } from '../src/period.ts'

test('Relative periods stay relative even when all publications are old', () => {
  const data = dataRange([{ date: '2023-01-03' }, { date: '2024-03-31' }])
  const options = presets('2026-12-20', data)
  assert.equal(options.find((p) => p.period === 'all').from, data.from)
  assert.ok(options.every((p) => !p.label.match(/20[0-9]{2}/)))
  assert.equal(resolveRange('2026-12-20', data, 'last_30_days').from, '2026-11-21')
  assert.equal(resolveRange('2026-12-21', data, 'last_30_days').from, '2026-11-22')
  assert.equal(resolveRange('2024-03-20', data, 'last_month').to, '2024-02-29')
  assert.equal(resolveRange('2024-02-29', data, 'last_12_months').from, '2023-03-01')
  assert.equal(resolveRange('2024-03-20', data, 'this_week').to, '2024-03-24')
  assert.equal(resolveRange('2026-12-20', data, null, '2024-02-01', '2024-02-29').to, '2024-02-29')
  assert.ok(!validRange({ from: '2025-02-29', to: '2025-03-12' }))
  assert.ok(!validRange({ from: '2025-04-29', to: '2025-03-12' }))
})
test('Fresh and historic publications can coexist without changing dates', () => {
  const data = { from: '2023-01-03', to: '2026-12-18' }
  assert.equal(resolveRange('2026-12-20', data).period, 'last_30_days')
  assert.equal(resolveRange('2026-12-20', data, 'all').from, data.from)
})
test('Recent data uses local calendar date rather than a draft picker end date', () => {
  const opts = presets('2026-01-01', { from: '2025-12-02', to: '2025-12-31' })
  assert.equal(opts.find((p) => p.label === 'Последние 7 дней').from, '2025-12-26')
  assert.equal(opts.find((p) => p.label === 'Прошлый месяц').to, '2025-12-31')
  assert.equal(opts.find((p) => p.label === 'Прошлая неделя').from, '2025-12-22')
})
test('Chart keeps each review and every topic once across months, boundary weeks and empty days', () => {
  const from = '2023-12-31',
    to = '2024-03-05'
  const entries = Array.from({ length: duration(from, to) }, (_, i) => ({
    date: shift(from, i),
    status: 'completed',
    pairs: [
      { topic_id: '1', sentiment: 'positive' },
      { topic_id: '2', sentiment: 'negative' },
    ],
  })).filter((_, i) => i % 5 !== 1)
  for (const topic of ['', '1']) {
    const { days, total } = summarize(entries, { from, to, topic })
    for (const unit of ['day', 'week', 'month']) {
      const series = groupDays(days, unit)
      for (const k of Object.keys(total))
        assert.equal(
          series.reduce((a, d) => a + d[k], 0),
          total[k],
        )
      assert.equal(series[0].date, from)
      assert.equal(series.at(-1).end, to)
      assert.equal(series[0].end, from)
      assert.equal(series[0].reviews, 1)
    }
  }
  assert.equal(unitFor(7, 300), 'day')
  assert.equal(unitFor(30, 960), 'day')
  assert.equal(unitFor(90, 960), 'week')
  assert.equal(unitFor(454, 300), 'month')
})
test('No imported reviews is different from zero matches for the selected topic', () => {
  const rows = [
    { date: '2026-12-17', status: 'completed', pairs: [{ topic_id: '102', sentiment: 'positive' }] },
  ]
  const { days } = summarize(rows, { topic: '104', from: '2026-12-17', to: '2026-12-18' })
  assert.deepEqual(
    groupDays(days, 'day').map((d) => [d.reviews, d.hasData]),
    [
      [0, true],
      [0, false],
    ],
  )
})
