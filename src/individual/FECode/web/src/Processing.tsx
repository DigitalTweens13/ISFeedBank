import { useEffect, useMemo, useState } from 'react'
import { directions, shortId, type Ticket } from '../mobile/flow.ts'
import { AnalyticsHeader } from './AnalyticsHeader.tsx'
import { PeriodPicker } from './PeriodPicker.tsx'
import { validRange, resolveRange, unitFor, type Range } from './period.ts'
import { replaceHash, routeIcons } from './Workspace.tsx'
import { activity, caseBuckets, examples, processing, type Closed } from './report.ts'
import { duration, number, dateLabel, type Filter } from './model.ts'
import { fetchCases, live } from './source.ts'
import { Icon, href, rangeLabel } from './ui.tsx'

function reaction(hours: number | null) {
  if (hours === null) return 'Нет данных'
  const minutes = Math.round(hours * 60)
  if (minutes === 0) return hours > 0 ? '< 1 мин' : '0 мин'
  return [
    minutes >= 60 ? Math.floor(minutes / 60) + ' ч' : '',
    minutes % 60 ? (minutes % 60) + ' мин' : '',
  ]
    .filter(Boolean)
    .join(' ')
}
const percent = (value: number | null) =>
  value === null ? 'Нет данных' : value.toLocaleString('ru-RU', { maximumFractionDigits: 1 }) + ' %'

function Closures({ items }: { items: Closed[] }) {
  const [limit, show] = useState(10)
  return (
    <details className="reportCases">
      <summary>
        Закрытые обращения · {number(items.length)} <Icon id="down" />
      </summary>
      {items.slice(0, limit).map((c) => (
        <div key={c.case_id}>
          <div>
            <strong>{c.preview || directions[c.direction]}</strong>
            <small>
              № {shortId(c.case_id!)} · {directions[c.direction]} · Закрыто{' '}
              {new Date(c.date).toLocaleDateString('ru-RU', { timeZone: 'UTC' })}
            </small>
          </div>
          <span>Первая реакция · {reaction(c.hours)}</span>
        </div>
      ))}
      {limit < items.length && (
        <button className="link" onClick={() => show(limit + 10)}>
          Показать ещё
        </button>
      )}
    </details>
  )
}
type Summary = ReturnType<typeof processing>
function Volume({ days }: { days: Summary['days'] }) {
  const [width, setWidth] = useState(320)
  const [chart, attach] = useState<HTMLDivElement | null>(null)
  useEffect(() => {
    if (!chart) return
    const obs = new ResizeObserver(([e]) => setWidth(e.contentRect.width))
    obs.observe(chart)
    return () => obs.disconnect()
  }, [chart])
  const first = days[0].date
  const n = duration(first, days.at(-1)!.date)
  const unit = unitFor(n, width / 2)
  const buckets = caseBuckets(days, unit)
  const max = Math.max(...buckets.map((b) => Math.max(b.received, b.closed)))
  const showLabels = width / buckets.length >= (max < 1000 ? 78 : 110)
  const title = { day: 'по дням', week: 'по неделям', month: 'по месяцам', quarter: 'по кварталам' }[
    unit
  ]
  return (
    <section className="volume">
      <div className="row">
        <h2>Обращения {title}</h2>
        <div className="volumeKey">
          <span>Поступило</span>
          <span>Закрыто</span>
        </div>
      </div>
      <div className={showLabels ? 'eventChart labelled' : 'eventChart'} ref={attach}>
        {buckets.map((b, index) => {
          const date = rangeLabel({ from: b.date, to: b.end })
          const text = date + ' · Поступило ' + number(b.received) + ' · Закрыто ' + number(b.closed)
          return (
            <div
              key={b.date}
              aria-label={text}
              role="img"
              tabIndex={0}
              style={{ '--anchor': ((index + 0.5) / buckets.length) * 100 + '%' } as React.CSSProperties}
              data-tooltip={text}
            >
              <i style={{ height: (b.received / max) * 100 + '%' }}>
                {showLabels && !!b.received && <span>{number(b.received)}</span>}
              </i>
              <i style={{ height: (b.closed / max) * 100 + '%' }}>
                {showLabels && !!b.closed && <span>{number(b.closed)}</span>}
              </i>
              {showLabels && <small>{dateLabel(b.date)}</small>}
            </div>
          )
        })}
      </div>
      {!showLabels && (
        <div className="row axisEnds">
          <span>{rangeLabel({ from: first, to: first })}</span>
          <span>{rangeLabel({ from: days.at(-1)!.date, to: days.at(-1)!.date })}</span>
        </div>
      )}
    </section>
  )
}

function Results({ result }: { result: Summary }) {
  const { total, rows, selected, days } = result
  const kpis = [
    ['inbox', 'Поступило', number(total.received), 'По дате создания'],
    ['check', 'Закрыто', number(total.closed), 'По дате закрытия'],
    [
      'clock',
      'Первая реакция',
      reaction(total.mean),
      total.timed ? 'В среднем по закрытым · ' + number(total.timed) : 'По закрытым обращениям',
    ],
    [
      'timer',
      'В срок среди реакций',
      total.measured ? number(total.onTime) + ' из ' + number(total.measured) : 'Нет данных',
      total.measured
        ? percent(total.sla) + ' среди реакций с известным сроком'
        : 'Нет реакций со сроком',
    ],
  ] as const
  return (
    <>
      <div className="caseMetrics">
        {kpis.map(([icon, name, value, detail]) => (
          <div key={name}>
            <div>
              <Icon id={icon} />
              {name}
            </div>
            <strong className={value === 'Нет данных' || value.length > 9 ? 'unknown' : ''}>
              {value}
            </strong>
            <small>{detail}</small>
          </div>
        ))}
      </div>
      {days.length > 1 && <Volume days={days} />}
      <section className="processing">
        <h2>Обработка по направлениям</h2>
        {total.received > 0 && (
          <p className="caseCaption">
            Взяли в работу {number(total.answered)} из {number(total.received)} поступивших за период.{' '}
            Просрочено без первой реакции на момент отчёта — {number(total.overdue)}.
          </p>
        )}
        <table className="directionTable" aria-label="Обработка по направлениям">
          <thead>
            <tr>
              <th>Направление</th>
              <th>Поступило</th>
              <th>Взято в работу</th>
              <th>В срок среди реакций</th>
              <th>Закрыто</th>
              <th>Первая реакция</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id}>
                <td>
                  <span className="directionName">
                    <Icon id={routeIcons[r.id]} />
                    {r.name}
                  </span>
                </td>
                <td data-label="Поступило">{number(r.received)}</td>
                <td data-label="Взято в работу">{number(r.answered)}</td>
                <td data-label="В срок среди реакций">{r.sla === null ? '—' : percent(r.sla)}</td>
                <td data-label="Закрыто">{number(r.closed)}</td>
                <td data-label="Первая реакция">{reaction(r.mean)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {live && selected.length > 0 && <Closures items={selected} />}
      </section>
    </>
  )
}

export function Reports({
  tickets,
  revision,
  today,
  filter,
  caseParams,
}: {
  tickets: Ticket[]
  revision: number
  today: string
  filter?: Filter
  caseParams: Record<string, string>
}) {
  const [snapshot, setSnapshot] = useState<ReturnType<typeof activity> | null>(() =>
    live ? null : activity(tickets, examples),
  )
  const [error, setError] = useState('')
  useEffect(() => {
    if (!live) return
    const c = new AbortController()
    setError('')
    setSnapshot(null)
    fetchCases(c.signal)
      .then((items) => {
        if (!c.signal.aborted) setSnapshot(activity(items))
      })
      .catch((e) => {
        if (!c.signal.aborted) setError(e.message)
      })
    return () => c.abort()
  }, [revision])
  const { casePeriod, closedFrom, closedTo } = caseParams
  const range =
    resolveRange(today, snapshot?.range, casePeriod, closedFrom, closedTo) ??
    resolveRange(today, undefined, 'last_30_days', null, null)!
  const { from, to } = range
  const result = useMemo(() => (snapshot ? processing(snapshot, from, to) : null), [snapshot, from, to])
  function apply(r: Range) {
    replaceHash(
      href(
        'reports',
        filter,
        r.period ? { casePeriod: r.period } : { closedFrom: r.from, closedTo: r.to },
      ),
    )
  }
  return (
    <>
      <AnalyticsHeader
        active="reports"
        filter={filter}
        caseParams={caseParams}
        range={range}
        rows={result?.days.length ? result.download : undefined}
      >
        <div className="filters">
          <PeriodPicker cases value={range} data={snapshot?.range} apply={apply} />
        </div>
      </AnalyticsHeader>
      {error ? (
        <p role="alert" className="notice">
          Не удалось загрузить обращения. {error}
        </p>
      ) : !result ? (
        <p className="notice" role="status">
          Загружаем обращения…
        </p>
      ) : result.days.length ? (
        <Results result={result} key={from + to} />
      ) : (
        <section className="empty" role="status">
          <h2>Нет обращений за период</h2>
          <p className="note">В эти даты обращения не поступали и не закрывались.</p>
          {snapshot?.range && validRange(snapshot.range) && (
            <button
              className="primary resetRange"
              onClick={() => apply({ ...snapshot.range!, period: 'all' })}
            >
              Показать все обращения
            </button>
          )}
        </section>
      )}
    </>
  )
}
