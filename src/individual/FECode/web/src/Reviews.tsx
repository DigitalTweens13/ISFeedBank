import { useEffect, useState } from 'react'
import { OutcomeDetails, OutcomeLabel } from './Outcomes.tsx'
import { ReviewTopics } from '../W05/ReviewTopics'
import { type Entry, type Stats, reviews, words, dateLabel } from './model.ts'
import { live, evidence, asResult, nameOf, sources } from './source.ts'
import { Filters, Key, Icon, href, type FilterProps } from './ui.tsx'
import {
  filterReviews,
  reviewParams,
  outcomeLabels,
  outcomeFilter,
  type RegistryFilters,
  type ReviewKey,
  type ReviewOptions,
} from './registry.ts'

const toneText = { positive: 'Позитив', neutral: 'Нейтрально', negative: 'Негатив' }
function Details({ entry, names }: { entry: Entry; names: Map<string, string> }) {
  const [data, setData] = useState<Awaited<ReturnType<typeof evidence>>>()
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    const c = new AbortController()
    evidence(entry.id, c.signal)
      .then(setData)
      .catch(() => {
        if (!c.signal.aborted) setFailed(true)
      })
    return () => c.abort()
  }, [entry.id])
  if (failed) return <p role="alert">Не удалось загрузить фрагменты. Закройте отзыв и откройте снова.</p>
  if (!data) return <p role="status">Загружаем фрагменты…</p>
  return <ReviewTopics result={asResult(entry.id, entry.pairs)} names={names} {...data} />
}

function labelFor(key: ReviewKey, value: string) {
  if (key === 'rating') return value === 'none' ? 'Без оценки' : value + ' из 5'
  if (key === 'source' && value === 'unknown') return 'Не указан'
  if (key === 'tone' && value === 'unassigned') return 'Без темы'
  const labels: Record<string, string> =
    key === 'source' ? sources : key === 'tone' ? toneText : outcomeLabels
  return Object.hasOwn(labels, value) ? labels[value] : value
}
function ReviewFilters({
  values,
  options,
  update,
  reset,
}: {
  values: RegistryFilters
  options: ReviewOptions
  update: (key: ReviewKey, value: string) => void
  reset?: () => void
}) {
  function field(key: ReviewKey, label: string) {
    const choices = [...options[key]]
    const selected = values[key]
    // Keep an active filter visible and removable even when search yields no results.
    if (selected && !options[key].has(selected)) choices.push(selected)
    choices.sort((a, b) => labelFor(key, a).localeCompare(labelFor(key, b), 'ru', { numeric: true }))
    return (
      <label className={values[key] ? 'active' : ''}>
        <select
          aria-label={label}
          disabled={!choices.length}
          name={key}
          value={values[key] ?? ''}
          onChange={(e) => update(key, e.target.value)}
        >
          <option value="">{label}</option>
          {choices.map((v) => (
            <option key={v} value={v}>
              {labelFor(key, v)}
            </option>
          ))}
        </select>
        <Icon id="down" />
      </label>
    )
  }
  return (
    <div className="registryFilters" role="group" aria-label="Фильтры реестра">
      {field('tone', 'Тональность')}
      {field('rating', 'Оценка клиента')}
      {field('source', 'Источник')}
      {field('outcome', 'Обработка жалобы')}
      {reset && (
        <button
          className="link"
          type="button"
          onClick={reset}
          title="Сбросить поиск и фильтры реестра, сохранив тему и период"
        >
          Сбросить
        </button>
      )}
    </div>
  )
}

export function Reviews(
  props: FilterProps & {
    entries: Entry[]
    stats: Stats
    params: URLSearchParams
    search: string
    setSearch: (value: string, pageUrl?: string) => void
  },
) {
  const { stats, params, filter: f, names } = props
  const { search, setSearch } = props
  const [expanded, setExpanded] = useState('')
  const values = reviewParams(params, props.entries)
  const outcome = outcomeFilter(values.outcome ?? null)
  const { list, decisions, options } = filterReviews(stats.list, f.topic, values, search)
  const topicIds = props.ids.filter((id) => id === f.topic || options.topic.has(id))
  const origin = params.get('origin') ?? f.topic
  function urlFor(next: RegistryFilters, page?: number) {
    return href('reviews', f, {
      ...(params.has('origin') ? { origin } : {}),
      ...next,
      ...(page ? { p: String(page) } : {}),
    })
  }
  function update(key: ReviewKey, value: string) {
    const next = { ...values }
    if (value) next[key] = value
    else delete next[key]
    setExpanded('')
    setSearch(search, urlFor(next))
  }
  function reset() {
    setExpanded('')
    setSearch('', urlFor({}))
  }
  const size = 8,
    pages = Math.ceil(list.length / size)
  const page = Math.max(1, Math.min(pages, Math.trunc(Number(params.get('p'))) || 1))
  function pageLink(n: number) {
    const url = urlFor(values, n)
    return {
      href: url,
      onClick: (e: React.MouseEvent<HTMLAnchorElement>) => {
        if (!search || e.altKey || e.shiftKey || e.ctrlKey || e.metaKey) return
        e.preventDefault()
        setSearch(search, url)
      },
    }
  }
  return (
    <>
      {params.has('origin') && (
        <a className="link back" href={href('overview', { ...f, topic: origin })}>
          <Icon id="back" />К аналитике
        </a>
      )}
      <div className={params.has('origin') ? 'row' : 'row title'}>
        <h1>Реестр отзывов</h1>
        <Filters {...props} ids={topicIds} />
      </div>
      <section className="entries">
        <div className="row search">
          <h2 aria-live="polite">{reviews(list.length)}</h2>
          <label className="registrySearch">
            <Icon id="search" />
            <input
              name="search"
              autoComplete="off"
              type="search"
              aria-label="Поиск по тексту или номеру обращения"
              placeholder="Текст или № обращения"
              value={search}
              onChange={(e) => {
                setSearch(e.target.value)
                setExpanded('')
              }}
            />
          </label>
        </div>
        <ReviewFilters
          values={values}
          options={options}
          update={update}
          reset={Object.keys(values).length || search ? reset : undefined}
        />
        {outcome && (
          <OutcomeLabel
            value={outcome}
            summary={
              outcome === 'registered'
                ? decisions +
                  ' ' +
                  words(decisions, 'обращение', 'обращения', 'обращений') +
                  ' по ' +
                  list.length +
                  ' ' +
                  words(list.length, 'отзыву', 'отзывам', 'отзывам')
                : decisions + ' ' + words(decisions, 'жалоба', 'жалобы', 'жалоб')
            }
          />
        )}
        {!list.length && <p className="note">Ничего не найдено. Измените поиск или фильтры.</p>}
        {list.slice((page - 1) * size, page * size).map((r) => (
          <article key={r.id}>
            <time dateTime={r.date}>
              {dateLabel(r.date, true)} {r.date.slice(0, 4)}
              <small>{r.source ? (sources[r.source] ?? r.source) : 'Источник не указан'}</small>
              {r.rating != null && <small>Оценка · {r.rating} из 5</small>}
            </time>
            <div>
              <p>{r.text}</p>
              {live && (
                <button
                  className="link explain"
                  aria-expanded={expanded === r.id}
                  onClick={() => setExpanded(expanded === r.id ? '' : r.id)}
                >
                  {expanded === r.id ? 'Скрыть разметку' : 'Посмотреть разметку'}
                </button>
              )}
            </div>
            <div>
              {r.pairs.length
                ? r.pairs.map(({ topic_id: id, sentiment: t }) => (
                    <Key kind={t} key={id}>
                      {nameOf(names, id)} · {toneText[t]}
                    </Key>
                  ))
                : 'Тема не определена'}
            </div>
            {live && expanded === r.id && (
              <div className="evidence">
                <Details entry={r} names={names} />
                {!!r.decisions?.length && <OutcomeDetails decisions={r.decisions} names={names} />}
              </div>
            )}
          </article>
        ))}
        {pages > 1 && (
          <div className="tips">
            {page > 1 && <a {...pageLink(page - 1)}>Назад</a>}
            <span>
              {page} из {pages}
            </span>
            {page < pages && <a {...pageLink(page + 1)}>Дальше</a>}
          </div>
        )}
      </section>
    </>
  )
}
