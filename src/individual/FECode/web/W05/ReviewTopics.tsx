import { reviewTopics, type Assignment, type Fragment, type ReviewResult } from './topics'
import './ReviewTopics.css'

export interface ReviewTopicsProps {
  result: ReviewResult
  fragments: readonly Fragment[]
  assignments: readonly Assignment[]
  names: ReadonlyMap<string, string>
}

const labels = {
  negative: 'Отрицательная',
  positive: 'Положительная',
  neutral: 'Нейтральная',
}

export function ReviewTopics({ result, fragments, assignments, names }: ReviewTopicsProps) {
  const topics = reviewTopics(result, fragments, assignments)
  if (!topics.length) return <p>Темы не определены</p>

  return (
    <div className="w05-topics">
      {topics.map(topic => (
        <details key={JSON.stringify([result.review_id, topic.topic_id])}>
          <summary>
            <strong>{names.get(topic.topic_id) ?? 'Тема ' + topic.topic_id}</strong>
            <span className="w05-tone" data-tone={topic.sentiment}>
              <span className="w05-hidden">Итоговая тональность. </span>
              {labels[topic.sentiment]}
            </span>
            {topic.mixed && <span className="w05-mixed">Есть похвала и жалоба</span>}
          </summary>
          {topic.mixed && (
            <p>В отзыве есть и похвала, и жалоба по этой теме. В статистике учтена одна оценка.</p>
          )}
          {topic.evidence.length === 0 && <p>Фрагменты по теме недоступны.</p>}
          {topic.evidence.map(fragment => (
            <div className="w05-quote" key={fragment.fragment_id}>
              <span className="w05-tone" data-tone={fragment.sentiment}>
                {labels[fragment.sentiment]}
              </span>
              <q>{fragment.text}</q>
            </div>
          ))}
        </details>
      ))}
    </div>
  )
}
