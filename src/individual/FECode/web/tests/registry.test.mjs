import test from 'node:test'
import assert from 'node:assert/strict'
import {
  defaultSort,
  filterReviews,
  nextSort,
  reviewParams,
  filtersForPeriod,
  sortTopics,
  topicColumns,
} from '../src/registry.ts'
import { summarize } from '../src/model.ts'

const rows = [
  {
    id: 'a',
    source: 'banki_ru',
    rating: 1,
    text: 'Карту одобрили, перевод завис',
    pairs: [
      { topic_id: '102', sentiment: 'positive' },
      { topic_id: '101', sentiment: 'negative' },
    ],
    decisions: [{ reason: 'registered', topic_id: '101', case_id: 'abc-123' }],
  },
  {
    id: 'b',
    source: 'sravni_ru',
    rating: 5,
    text: 'Карту долго ждали',
    pairs: [
      { topic_id: '102', sentiment: 'negative' },
      { topic_id: '104', sentiment: 'negative' },
    ],
    decisions: [
      { reason: 'registered', topic_id: '102', case_id: 'xyz' },
      { reason: 'no_route', topic_id: '104' },
    ],
  },
  { id: 'c', text: 'Без оценки', pairs: [] },
].map((r) => ({ ...r, status: 'completed', date: '2026-12-18' }))

test('Topic, tone and complaint match within one review/topic pair', () => {
  const ids = (topic, filters, query = '') =>
    filterReviews(rows, topic, filters, query).list.map((r) => r.id)
  assert.deepEqual(ids('102', { tone: 'negative' }), ['b'])
  assert.deepEqual(ids('102', { tone: 'positive' }), ['a'])
  assert.deepEqual(ids('', { tone: 'negative' }), ['a', 'b'])
  assert.deepEqual(ids('', { tone: 'positive', outcome: 'registered' }), [])
  assert.deepEqual(ids('102', { outcome: 'no_route' }), [])
  assert.deepEqual(ids('102', { tone: 'negative', outcome: 'registered' }, '№ abc…'), [])
  assert.deepEqual(ids('101', { tone: 'negative', outcome: 'registered' }, '№ abc…'), ['a'])
  assert.equal(filterReviews(rows, '102', { outcome: 'registered' }, '').decisions, 1)
})
test('Rating belongs to a review, even when individual topics have different sentiments', () => {
  const result = filterReviews(
    rows,
    '102',
    { tone: 'positive', source: 'banki_ru', rating: '1' },
    'КАРТУ',
  )
  assert.deepEqual(
    result.list.map((r) => r.id),
    ['a'],
  )
  assert.deepEqual(
    filterReviews(rows, '', { source: 'unknown', rating: 'none', tone: 'unassigned' }, '').list,
    [rows[2]],
  )
  assert.deepEqual(
    reviewParams(new URLSearchParams('tone=mixed&source=bogus&rating=0&outcome=wrong'), []),
    {},
  )
})
test('All table tone counts equal review drilldowns, no duplicates', () => {
  const s = summarize(rows, { topic: '', from: '2026-12-01', to: '2026-12-31' })
  for (const row of s.rows) {
    for (const tone of ['positive', 'negative', 'neutral']) {
      assert.equal(filterReviews(s.list, row.id, { tone }, '').list.length, row[tone])
    }
  }
})
test('Every column cycles ascending, descending, original without mutating dashboard rows', () => {
  const data = [
    { id: 'Б', reviews: 11, positive: 1, negative: 10, neutral: 0 },
    { id: 'А', reviews: 6, positive: 2, negative: 3, neutral: 1 },
  ]
  for (const column of topicColumns) {
    const first = nextSort(defaultSort, column)
    const sorted = sortTopics(data, first, (id) => id)
    const second = nextSort(first, column)
    const reset = nextSort(second, column)
    assert.deepEqual(first, { column, ascending: true })
    assert.deepEqual(second, { column, ascending: false })
    assert.equal(reset, null)
    assert.deepEqual(
      sortTopics(data, reset, (id) => id),
      data,
    )
    assert.deepEqual(nextSort(reset, column), first)
    const reversed = sortTopics(data, second, (id) => id)
    assert.deepEqual(sorted, [...reversed].reverse())
    if (column === 'topic') assert.equal(sorted[0].id, 'А')
    if (column === 'negative') assert.equal(sorted[0].negative, 3)
  }
  assert.deepEqual(
    data.map((r) => r.id),
    ['Б', 'А'],
  )
})
test('Switching columns starts with ascending even after descending', () => {
  for (const ascending of [true, false]) {
    assert.deepEqual(nextSort({ column: 'positive', ascending }, 'negative'), {
      column: 'negative',
      ascending: true,
    })
  }
})

test('Choices use the matching topic, including case search and complaint reason', () => {
  const { options } = filterReviews(rows, '', { tone: 'positive' }, '')
  assert.deepEqual([...options.source], ['banki_ru'])
  assert.deepEqual([...options.topic], ['102'])
  assert.deepEqual([...options.rating], ['1'])
  assert.equal(options.outcome.size, 0)
  assert.deepEqual([...options.tone], ['positive', 'negative', 'unassigned'])
  const byCase = filterReviews(rows, '', {}, '№ abc…').options
  assert.deepEqual([...byCase.topic], ['101'])
  assert.deepEqual([...byCase.tone], ['negative'])
  assert.deepEqual([...byCase.outcome], ['registered'])
  const complaint = filterReviews(rows, '104', { outcome: 'no_route' }, '').options
  assert.deepEqual([...complaint.topic], ['104'])
  assert.deepEqual([...complaint.source], ['sravni_ru'])
  assert.deepEqual([...complaint.tone], ['negative'])
})
test('Choice lists respect the other filters but allow switching within a field', () => {
  const { options } = filterReviews(rows, '102', { source: 'banki_ru' }, 'карту')
  assert.deepEqual([...options.source], ['banki_ru', 'sravni_ru'])
  assert.deepEqual([...options.topic], ['102', '101'])
  assert.deepEqual([...options.tone], ['positive'])
  assert.deepEqual([...options.rating], ['1'])
  assert.deepEqual([...options.outcome], [])
  const none = filterReviews(rows, '', {}, 'Без оценки').options
  assert.deepEqual([...none.rating], ['none'])
  assert.deepEqual([...none.source], ['unknown'])
  assert.deepEqual([...none.tone], ['unassigned'])
})
test('Only observed values are available, including new sources and routing codes', () => {
  const r = [
    { ...rows[1], source: 'other', rating: 4, decisions: [{ topic_id: '102', reason: 'new_reason' }] },
  ]
  const q = new URLSearchParams('source=other&rating=4&outcome=new_reason&tone=negative')
  assert.deepEqual(reviewParams(q, r), Object.fromEntries(q))
  const { options } = filterReviews(r, '', {}, '')
  assert.deepEqual([...options.rating], ['4'])
  assert.deepEqual([...options.outcome], ['new_reason'])
  assert.deepEqual([...options.tone], ['negative'])
})
test('Period changes remove incompatible values, keep valid ones and ignore unfinished reviews', () => {
  const other = { ...rows[1], date: '2024-02-05' }
  const data = [rows[0], other, { ...rows[2], status: 'queued' }]
  const next = { from: '2026-12-01', to: '2026-12-31', topic: '102' }
  const values = { source: 'sravni_ru', rating: '5', tone: 'positive' }
  assert.deepEqual(filtersForPeriod(data, next, values), { topic: '102', values: { tone: 'positive' } })
  assert.deepEqual(filtersForPeriod(data, { ...next, topic: '104' }, { source: 'banki_ru' }), {
    topic: '',
    values: { source: 'banki_ru' },
  })
  assert.deepEqual(filtersForPeriod(data, next, { rating: 'none' }), { topic: '102', values: {} })
})
