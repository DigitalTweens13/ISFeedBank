import { validRange } from './period.ts'
import { Trend } from './Trend.tsx'
import { tones, labels, number, words, reviews, type Stats } from './model.ts'
import { Icon, Key, Filters, rangeLabel, type FilterProps } from './ui.tsx'
import { Outcomes } from './Outcomes.tsx'
import { sortTopics } from './registry.ts'
import { TopicTable, type Sorting } from './TopicTable.tsx'
import { AnalyticsHeader } from './AnalyticsHeader.tsx'
import { nameOf, sources } from './source.ts'
const percent = new Intl.NumberFormat('ru-RU', { style: 'percent', maximumFractionDigits: 1 })
export function Dashboard(
  props: FilterProps &
    Sorting & {
      stats: Stats
      partial: boolean
      exportReady: boolean
      caseParams: Record<string, string>
    },
) {
  const { stats: s, filter: f, names } = props
  const n = s.total.reviews
  const firstSource = s.list[0]?.source
  const sourceLabel =
    firstSource && s.list.every((row) => row.source === firstSource) ? sources[firstSource] : undefined
  const status = props.partial
    ? 'Неполные данные · часть отзывов недоступна'
    : s.failed || s.pending
      ? 'За период в обработке ' + s.pending + ', с ошибкой ' + s.failed
      : 'Разметка по темам завершена'
  return (
    <>
      <AnalyticsHeader
        active="overview"
        filter={f}
        caseParams={props.caseParams}
        range={f}
        rows={
          props.exportReady && n
            ? [
                ['Дата публикации', f.from, f.to],
                ['Тема', 'Отзывы', ...tones.map((t) => labels[t])],
                ...sortTopics(s.rows, props.sort, (id) => nameOf(names, id)).map((r) => [
                  nameOf(names, r.id),
                  r.reviews,
                  ...tones.map((t) => r[t]),
                ]),
                ['Всего уникальных отзывов', n, '', '', ''],
                ['Оценки по темам', '', ...tones.map((t) => s.total[t])],
              ]
            : undefined
        }
      >
        <Filters {...props} />
      </AnalyticsHeader>
      {!n ? (
        <section className="empty" role="status">
          <h2>{props.partial ? 'Нет доступных отзывов' : 'Нет данных'}</h2>
          <p className="note">
            {props.partial || s.failed || s.pending
              ? status
              : props.available && f.from > props.available.to
                ? 'Последний загруженный отзыв опубликован ' +
                  rangeLabel({ from: props.available.to, to: props.available.to }) +
                  '. Выберите более ранний период.'
                : 'Нет обработанных отзывов. Измените период или тему.'}
          </p>
          {props.available && validRange(props.available) && (
            <button
              className="primary resetRange"
              onClick={() => props.change({ ...props.available!, topic: '', period: 'all' })}
            >
              Показать все отзывы
            </button>
          )}
        </section>
      ) : (
        <>
          <div className="cover">
            <img className="heroArt" alt="" width="520" height="230" src="./quotes.svg" />
            <div className="summary" aria-live="polite">
              <h2 key={n}>{reviews(n)}</h2>
              <p>
                {!props.partial && !s.failed && !s.pending && <Icon id="check" />}
                {sourceLabel && !props.partial && !s.failed && !s.pending ? sourceLabel + ' · ' : ''}
                {status}
              </p>
            </div>
          </div>
          <section className="tone">
            <div className="row">
              <h2>Тональность по темам</h2>
              <span className="smallTotal">
                {number(s.ratings)} {words(s.ratings, 'оценка', 'оценки', 'оценок')}
              </span>
            </div>
            {s.ratings ? (
              <>
                <div className="toneBar" aria-hidden="true">
                  {tones.map((t) => (
                    <i className={t} key={t} style={{ flexGrow: (100 * s.total[t]) / s.ratings }} />
                  ))}
                </div>
                <div className="breakdown">
                  {tones.map((t) => (
                    <Key key={t} kind={t}>
                      {labels[t]}{' '}
                      <strong>
                        {number(s.total[t])} · {percent.format(s.total[t] / s.ratings)}
                      </strong>
                    </Key>
                  ))}
                </div>
                <p className="note">Один отзыв может затрагивать несколько тем.</p>
              </>
            ) : (
              <p className="note">В этих отзывах темы не определены.</p>
            )}
            <Outcomes filter={f} list={s.list} />
          </section>
          <Trend days={s.days} key={f.from + f.to} />
          <TopicTable rows={s.rows} filter={f} names={names} sort={props.sort} onSort={props.onSort} />
        </>
      )}
    </>
  )
}
