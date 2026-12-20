import { useRef, useState } from 'react'
import { maxPeriodDays, dateKey, dateLabel, duration, shift, words } from './model.ts'
import { localDay, mondayIndex, monthAt, monthStart, presets, validRange, type Range } from './period.ts'
import { Icon, rangeLabel, useDisclosure } from './ui.tsx'

const monthName = new Intl.DateTimeFormat('ru-RU', { month: 'long', year: 'numeric', timeZone: 'UTC' })
const tiny = (d: string) => d.split('-').reverse().join('.')
export function PeriodPicker({
  value,
  data,
  apply,
  cases = false,
}: {
  cases?: boolean
  value: Range
  data?: Range
  apply: (r: Range) => void
}) {
  const heading = cases ? 'Поступление и закрытие обращений' : 'Дата публикации'
  const modal = useRef<HTMLDialogElement>(null)
  const [draft, setDraft] = useState<Range>(value)
  const [month, showMonth] = useState(monthStart(value.to))
  const [today, setToday] = useState(localDay)
  const [anchor, setAnchor] = useState('')
  const [hover, setHover] = useState('')
  const menu = useDisclosure()
  const options = presets(today, data)
  const current = options.find((p) => p.period === value.period)
  const count = duration(draft.from, draft.to)
  const valid = validRange(draft)
  const { from, to } = draft
  function reset({ from, to }: Range) {
    setDraft({ from, to })
    setAnchor('')
    setHover('')

    if (dateKey(to)) showMonth(monthStart(to))
  }
  function pick(d: string) {
    if (anchor) {
      reset({ from: d < anchor ? d : anchor, to: d < anchor ? anchor : d })
    } else {
      setAnchor(d)
      setHover('')

      setDraft({ from: d, to: d })
    }
  }
  const low = anchor && hover && hover < anchor ? hover : from
  const high = anchor && hover && hover > anchor ? hover : to
  const offset = mondayIndex(month)
  const days = new Date(Date.UTC(+month.slice(0, 4), +month.slice(5, 7), 0)).getUTCDate()
  function closeMenu() {
    if (menu.current) {
      menu.current.open = false
      menu.current.querySelector('summary')?.focus()
    }
  }
  function manual() {
    closeMenu()
    setToday(localDay())
    reset(value)
    modal.current?.showModal()
  }
  return (
    <>
      <div className="periodControls">
        <details
          ref={menu}
          className="rangeMenu"
          onToggle={(e) => {
            if (e.currentTarget.open) setToday(localDay())
          }}
        >
          <summary className="date" title={rangeLabel(value)}>
            <Icon id="bolt" />
            <span>{current?.label ?? rangeLabel(value)}</span>
            <Icon id="down" />
          </summary>
          <div className="quickRanges" aria-label="Быстрые периоды">
            <div className="rangeHeading">{heading}</div>
            <div className="rangeChoices">
              {options.map((p) => (
                <button
                  key={p.period}
                  type="button"
                  aria-pressed={p.period === value.period}
                  title={rangeLabel(p)}
                  onClick={() => {
                    closeMenu()
                    apply({ from: p.from, to: p.to, period: p.period })
                  }}
                >
                  {p.label}
                </button>
              ))}
              <button type="button" className="chooseCustom" onClick={manual}>
                <Icon id="calendar" />
                Свой период
              </button>
            </div>
            {data && (
              <div className="rangeCoverage">
                {cases ? 'Последнее событие' : 'Последний отзыв'} · {tiny(data.to)}
              </div>
            )}
          </div>
        </details>
        <button
          type="button"
          className="calendarToggle"
          aria-label="Выбрать даты вручную"
          title="Выбрать даты вручную"
          aria-haspopup="dialog"
          onClick={manual}
        >
          <Icon id="calendar" />
        </button>
      </div>
      <dialog
        ref={modal}
        className="periodDialog"
        aria-labelledby="range-title"
        onClick={(e) => {
          if (e.target === e.currentTarget) modal.current?.close()
        }}
      >
        <form
          onSubmit={(e) => {
            e.preventDefault()
            if (valid) {
              modal.current?.close()
              apply(draft)
            }
          }}
        >
          <div className="row">
            <h2 id="range-title">{heading}</h2>
            <button
              type="button"
              className="close"
              aria-label="Закрыть"
              onClick={() => modal.current?.close()}
            >
              <Icon id="close" />
            </button>
          </div>
          {data && (
            <p className="coverage">
              Данные за {tiny(data.from)} — {tiny(data.to)}
            </p>
          )}
          <div className="periodBody">
            <div className="calendarPanel">
              <div className="dates">
                {(['from', 'to'] as const).map((key) => (
                  <label key={key}>
                    {key === 'from' ? 'С' : 'По'}
                    <input
                      type="date"
                      name={key}
                      required
                      min="1900-01-01"
                      max="9999-12-31"
                      value={draft[key]}
                      onChange={(e) => {
                        const d = e.currentTarget.value
                        setDraft({ ...draft, [key]: d })
                        setAnchor('')
                        setHover('')

                        if (dateKey(d)) showMonth(monthStart(d))
                      }}
                    />
                  </label>
                ))}
              </div>
              <div className="monthNav row">
                <button
                  type="button"
                  aria-label="Предыдущий месяц"
                  disabled={month <= '1900-01-01'}
                  onClick={() => showMonth(monthAt(month, -1))}
                >
                  <Icon id="back" />
                </button>
                <strong aria-live="polite">{monthName.format(new Date(month))}</strong>
                <button
                  type="button"
                  aria-label="Следующий месяц"
                  disabled={month >= '9999-12-01'}
                  onClick={() => showMonth(monthAt(month, 1))}
                >
                  <Icon id="arrow" />
                </button>
              </div>
              <div className="monthGrid" onPointerLeave={() => setHover('')}>
                {'Пн Вт Ср Чт Пт Сб Вс'.split(' ').map((d) => (
                  <span key={d}>{d}</span>
                ))}
                {Array.from({ length: days }, (_, i) => {
                  const d = shift(month, i)
                  return (
                    <button
                      key={d}
                      type="button"
                      style={!i ? { gridColumnStart: offset + 1 } : undefined}
                      aria-label={dateLabel(d, true) + ' ' + d.slice(0, 4)}
                      aria-pressed={from <= d && d <= to}
                      aria-current={d === today ? 'date' : undefined}
                      className={d === low || d === high ? 'edge' : d > low && d < high ? 'inside' : ''}
                      onPointerEnter={(e) => {
                        if (anchor && e.pointerType === 'mouse') setHover(d)
                      }}
                      onClick={() => pick(d)}
                    >
                      {i + 1}
                    </button>
                  )
                })}
              </div>
            </div>
          </div>
          <div className="periodActions">
            <span role="status">
              {!dateKey(from) || !dateKey(to)
                ? 'Укажите обе даты'
                : from > to
                  ? 'Начало периода позже конца'
                  : count > maxPeriodDays
                    ? 'Максимум ' + maxPeriodDays + ' дней'
                    : anchor
                      ? 'Выберите вторую дату или примените один день'
                      : data && (to < data.from || from > data.to)
                        ? cases
                          ? 'За этот период обращений нет'
                          : 'За этот период отзывов нет'
                        : count + ' ' + words(count, 'день', 'дня', 'дней')}
            </span>
            <button type="button" className="cancelPeriod" onClick={() => modal.current?.close()}>
              Отмена
            </button>
            <button type="submit" className="primary" disabled={!valid}>
              Применить
            </button>
          </div>
        </form>
      </dialog>
    </>
  )
}
