import test from 'node:test'
import assert from 'node:assert/strict'
import { empty, shift, duration } from '../src/model.ts'
import { groupDays, throughLastData, unitFor } from '../src/period.ts'
import { totalRatings, shareBands, tickLabel, trendScale } from '../src/stack.ts'

function day(date, counts) {
  return { ...empty(), date, hasData: !!counts, ...counts }
}
test('A weekly share uses topic counts, not daily averages or review counts', () => {
  const weekly = groupDays(
    [
      day('2026-12-14', { reviews: 1, positive: 1 }),
      day('2026-12-15', { reviews: 1, negative: 2, neutral: 1 }),
    ],
    'week',
  )
  assert.equal(weekly.length, 1)
  assert.equal(totalRatings(weekly[0]), 4)
  const [band] = shareBands(weekly, 10, 0, 100)
  assert.match(band.positive, /V75H/)
  assert.match(band.neutral, /V50H/)
})
test('Missing days and days with zero ratings break the area, including single-day islands', () => {
  const input = [
    { positive: 3 },
    null,
    { negative: 1 },
    { reviews: 1 },
    { neutral: 1 },
    { positive: 1 },
  ].map((counts, i) => day(shift('2026-12-14', i), counts))
  const bands = shareBands(groupDays(input, 'day'), 10, 0, 100)
  assert.deepEqual(
    bands.map((b) => [b.start, b.end]),
    [
      [0, 0],
      [2, 2],
      [4, 5],
    ],
  )
  assert.doesNotMatch(JSON.stringify(bands), /NaN|Infinity/)
  assert.deepEqual(shareBands(groupDays([day('2026-12-16', {})], 'day'), 10, 0, 100), [])
})
test('Narrow view groups long ranges by calendar quarter, clipping both ends', () => {
  const start = '2023-01-03',
    end = '2026-12-18'
  const days = Array.from({ length: duration(start, end) }, (_, i) =>
    day(shift(start, i), { reviews: 1, neutral: 1 }),
  )
  const unit = unitFor(days.length, 320)
  assert.equal(unit, 'quarter')
  const series = groupDays(days, unit)
  assert.equal(series.length, 16)
  assert.deepEqual(
    series.slice(0, 2).map((d) => [d.date, d.end]),
    [
      [start, '2023-03-31'],
      ['2023-04-01', '2023-06-30'],
    ],
  )
  assert.equal(series[4].reviews, 91)
  assert.equal(series.at(-1).end, end)
  assert.equal(
    series.reduce((a, d) => a + totalRatings(d), 0),
    days.length,
  )
})

test('Chart clips only missing trailing dates before grouping, preserving filters, gaps and zero topic matches', () => {
  const days = [{ negative: 1 }, null, { positive: 1 }, { reviews: 0 }, null, null].map((counts, i) =>
    day(shift('2026-12-15', i), counts),
  )
  const visible = throughLastData(days)
  assert.equal(days.at(-1).date, '2026-12-20')
  assert.deepEqual(
    visible.map((d) => d.hasData),
    [true, false, true, true],
  )
  for (const unit of ['day', 'week', 'month', 'quarter']) {
    const groups = groupDays(visible, unit)
    assert.equal(groups.at(-1).end, '2026-12-18')
    assert.equal(
      groups.reduce((sum, d) => sum + totalRatings(d), 0),
      2,
    )
  }
  assert.deepEqual(throughLastData(days.slice(-2)), [])
  assert.equal(throughLastData(visible), visible)
})

test('Date ticks use the first three letters on every screen', () => {
  const names = 'янв фев мар апр май июн июл авг сен окт ноя дек'.split(' ')
  names.forEach((name, i) => {
    const date = '2026-' + String(i + 1).padStart(2, '0') + '-03'
    assert.equal(tickLabel(date, 'day'), '3 ' + name)
    assert.equal(tickLabel(date, 'week'), '3 ' + name)
    assert.equal(tickLabel(date, 'month'), name + ' 26')
  })
  assert.equal(tickLabel('2026-10-01', 'quarter'), '4 кв. 26')
})
test('Axis keeps a constant stride and room at both ends', () => {
  assert.equal(trendScale(28, 992).step, 3)
  for (const width of [240, 320, 480, 600, 992]) {
    for (let n = 1; n <= 62; n++) {
      const { inset, interval, step } = trendScale(n, width)
      assert.ok(step >= 1 && Number.isInteger(step))
      assert.ok(inset + interval / 2 >= 25.99)
      assert.ok(Math.abs(2 * inset + interval * n - width) < 0.001)
      assert.ok(interval * step >= 57.99)
    }
  }
})
