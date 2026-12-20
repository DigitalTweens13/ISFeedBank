import { directions, shortId, statuses, type Direction, type State } from '../mobile/flow.ts'
import { number, type Decision, type Entry, type Filter } from './model.ts'
import { href, Icon } from './ui.tsx'

import { outcomeLabels as labels, outcomeFilter } from './registry.ts'

export function Outcomes({ list, filter }: { list: Entry[]; filter: Filter }) {
  const count = { registered: 0, no_route: 0, outside_scope: 0 }
  for (const entry of list) {
    for (const decision of entry.decisions ?? []) {
      if (filter.topic && filter.topic !== decision.topic_id) continue
      const key = outcomeFilter(decision.reason)
      if (key) count[key]++
    }
  }
  if (!Object.values(count).some(Boolean)) return null
  return (
    <div className="outcomes" role="group" aria-label="Результаты обработки жалоб">
      {(Object.keys(count) as (keyof typeof count)[]).map((key) => {
        const body = (
          <>
            <span>{labels[key]}</span>
            <strong>{number(count[key])}</strong>
          </>
        )
        return count[key] ? (
          <a key={key} href={href('reviews', filter, { outcome: key, origin: filter.topic })}>
            {body}
            <Icon id="right" />
          </a>
        ) : (
          <div key={key}>{body}</div>
        )
      })}
    </div>
  )
}

export function OutcomeLabel({ value, summary }: { value: keyof typeof labels; summary: string }) {
  const note = {
    registered: 'Один отзыв может затрагивать несколько направлений',
    no_route: 'Для темы не задан активный маршрут',
    outside_scope: 'В разметке нет подтверждения жалобы на услугу этого направления',
  }
  return (
    <div className="outcomeFilter">
      <strong>{summary}</strong>
      <span>{note[value]}</span>
    </div>
  )
}

export function OutcomeDetails({ decisions, names }: { decisions: Decision[]; names: Map<string, string> }) {
  return (
    <div className="outcomeDetails">
      <h3>Обработка жалоб</h3>
      {decisions.map((d) => {
        const booked = d.case_id && d.direction && Object.hasOwn(directions, d.direction)
        const status = d.status && Object.hasOwn(statuses, d.status) ? statuses[d.status as State] : null
        return (
          <div key={d.topic_id}>
            <span className="flowIcon">
              <Icon id={booked ? 'inbox' : 'flag'} />
            </span>
            <div>
              <strong>{names.get(d.topic_id) ?? d.topic_id}</strong>
              <small>
                {booked
                  ? directions[d.direction as Direction] + ' · № ' + shortId(d.case_id!)
                  : d.reason === 'outside_scope'
                    ? 'Жалоба вне зоны ответственности направления'
                    : d.reason === 'no_route'
                      ? 'Нет активного маршрута для темы'
                      : 'Нет данных о маршруте'}
              </small>
            </div>
            <span className={booked ? 'caseState' : 'readOnly'}>
              {booked ? (status ?? 'Зарегистрировано') : 'Только в аналитике'}
            </span>
          </div>
        )
      })}
    </div>
  )
}
