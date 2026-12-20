export type Sentiment = 'positive' | 'neutral' | 'negative'
export type ReviewResult = {
  review_id: string
  pairs: { topic_id: string; sentiment: Sentiment }[]
}
export type Fragment = {
  fragment_id: string
  review_id: string
  start: number
  text: string
  sentiment: Sentiment
}
export type Assignment = { fragment_id: string; topic_id: string | null }

export function reviewTopics(
  result: ReviewResult,
  fragments: readonly Fragment[],
  assignments: readonly Assignment[],
) {
  const index = new Map<string, Fragment>()
  for (const fragment of fragments) {
    if (fragment.review_id === result.review_id) index.set(fragment.fragment_id, fragment)
  }
  const groups = new Map<string, Map<string, Fragment>>()
  for (const { fragment_id, topic_id } of assignments) {
    const fragment = index.get(fragment_id)
    if (!fragment || topic_id === null) continue
    let group = groups.get(topic_id)
    if (!group) {
      group = new Map()
      groups.set(topic_id, group)
    }
    group.set(fragment_id, fragment)
  }
  // Итог приходит из /result. Пометка относится только к сохранённым фрагментам.
  return result.pairs.map(pair => {
    const evidence = Array.from(groups.get(pair.topic_id)?.values() ?? [])
      .sort((a, b) => a.start - b.start)
    const mixed = evidence.some(f => f.sentiment === 'positive')
      && evidence.some(f => f.sentiment === 'negative')
    return { ...pair, mixed, evidence }
  })
}
