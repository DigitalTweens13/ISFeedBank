import { useMemo } from 'react'
import { labels, number, tones, type Row, type Filter } from './model.ts'
import { nameOf } from './source.ts'
import { Icon, Key, href } from './ui.tsx'
import { nextSort, sortTopics, topicColumns, type SortColumn, type TopicSort } from './registry.ts'

const headings = { topic: 'Тема', reviews: 'Отзывы', ...labels }
const short = { positive: 'Позитив', neutral: 'Нейтр.', negative: 'Негатив' }

export type Sorting = { sort: TopicSort; onSort: (sort: TopicSort) => void }
export function TopicTable({
  rows,
  filter,
  names,
  sort,
  onSort,
}: Sorting & { rows: Row[]; filter: Filter; names: Map<string, string> }) {
  const sorted = useMemo(() => sortTopics(rows, sort, (id) => nameOf(names, id)), [rows, sort, names])
  const direction = sort?.ascending ? 'ascending' : 'descending'
  const orderIcon = !sort ? 'sort' : sort.ascending ? 'asc' : 'desc'
  return (
    <section className="details">
      <div className="row">
        <h2 id="topic-table" tabIndex={-1}>
          Отзывы по темам
        </h2>
        <a className="link" href={href('reviews', filter, { origin: filter.topic })}>
          Реестр отзывов <Icon id="arrow" />
        </a>
      </div>
      <div className="mobileSort">
        <label>
          <select
            aria-label="Сортировать по"
            value={sort?.column ?? ''}
            onChange={(e) =>
              onSort(e.target.value ? nextSort(sort, e.target.value as SortColumn) : null)
            }
          >
            <option value="">По умолчанию</option>
            {topicColumns.map((col) => (
              <option key={col} value={col}>
                {headings[col]}
              </option>
            ))}
          </select>
          <Icon id="down" />
        </label>
        <button
          type="button"
          disabled={!sort}
          aria-label={
            !sort
              ? 'Порядок по умолчанию'
              : sort.ascending
                ? 'Сортировать по убыванию'
                : 'Сбросить сортировку'
          }
          onClick={() => sort && onSort(nextSort(sort, sort.column))}
        >
          <Icon id={orderIcon} />
        </button>
      </div>
      <div className="scroller">
        <table aria-label="Распределение отзывов по темам">
          <thead>
            <tr>
              {topicColumns.map((col) => {
                const active = col === sort?.column
                return (
                  <th scope="col" key={col} aria-sort={active ? direction : undefined}>
                    <button
                      className="sortHeader"
                      type="button"
                      aria-label={headings[col]}
                      title={
                        !active
                          ? 'Сортировать по возрастанию'
                          : sort.ascending
                            ? 'Сортировать по убыванию'
                            : 'Сбросить сортировку'
                      }
                      onClick={() => onSort(nextSort(sort, col))}
                    >
                      {col === 'reviews' || col === 'topic' ? (
                        headings[col]
                      ) : (
                        <Key kind={col}>{headings[col]}</Key>
                      )}
                      <Icon id={active ? orderIcon : 'sort'} />
                    </button>
                  </th>
                )
              })}
              <th aria-label="Перейти" />
            </tr>
          </thead>
          <tbody>
            {sorted.map((r) => {
              const topic = nameOf(names, r.id)
              const link = (tone?: string) =>
                href(
                  'reviews',
                  { ...filter, topic: r.id },
                  { origin: filter.topic, ...(tone ? { tone } : {}) },
                )
              return (
                <tr data-topic={r.id} key={r.id}>
                  <td>
                    <a href={link()}>{topic}</a>
                  </td>
                  <td data-label="Отзывы">{number(r.reviews)}</td>
                  {tones.map((t) => (
                    <td key={t} data-label={short[t]} aria-label={labels[t] + ' ' + number(r[t])}>
                      {r[t] ? (
                        <a
                          className="toneLink"
                          aria-label={topic + ', ' + labels[t].toLowerCase() + ' · ' + number(r[t])}
                          href={link(t)}
                        >
                          {number(r[t])}
                        </a>
                      ) : (
                        0
                      )}
                    </td>
                  ))}
                  <td>
                    <Icon id="right" />
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <footer>Нажмите на тему для всех отзывов по ней или на число для отбора по тональности.</footer>
    </section>
  )
}
