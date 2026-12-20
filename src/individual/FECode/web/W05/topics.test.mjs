import { test } from 'node:test'
import assert from 'node:assert/strict'
import { reviewTopics } from './topics.ts'

const part = (fragment_id, sentiment, start, review_id = 'a') =>
  ({ fragment_id, review_id, start, sentiment, text: fragment_id })
const praise = part('fast', 'positive', 0)
const complaint = part('fee', 'negative', 20)
const neutral = part('info', 'neutral', 40)
const result = { review_id: 'a', pairs: [{ topic_id: '101', sentiment: 'negative' }] }
const link = (fragment_id, topic_id = '101') => ({fragment_id, topic_id})
test('Одна тема, две оценки фраз, один итог из /result', () => {
  const [topic] = reviewTopics(result, [complaint, praise], [link('fee'), link('fast')])
  assert.equal(topic.mixed, true)
  assert.equal(topic.sentiment, 'negative')
  assert.deepEqual(topic.evidence, [praise, complaint])
})
test('Похвала другой теме, чужому отзыву или без темы не создаёт пометку', () => {
  const rows = reviewTopics({...result, pairs: [...result.pairs, {topic_id:'104',sentiment:'positive'}]},
    [complaint, praise, neutral, part('other','positive',0,'b'),part('free','positive',50)],
    [link('fee'),link('fast','104'),link('info'),link('other'),link('free',null)])
  assert.deepEqual(rows.map(x=>x.mixed),[false,false])
  assert.deepEqual(rows[0].evidence,[complaint,neutral])
})
test('Одна фраза может относиться к двум темам', () => {
  const rows = reviewTopics({...result,pairs:[...result.pairs,{topic_id:'102',sentiment:'positive'}]},
    [complaint,praise], [link('fast'),link('fast','102'),link('fee')])
  assert.deepEqual(rows.map(x=>x.mixed),[true,false])
})
