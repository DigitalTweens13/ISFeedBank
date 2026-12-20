import { memo, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { labels, number, reviews, words, tones, type Day } from './model.ts'
import { Key, rangeLabel } from './ui.tsx'
import { groupDays, throughLastData, unitFor, type Bucket, type Unit } from './period.ts'
import { totalRatings, shareBands, tickLabel, trendScale } from './stack.ts'

const units = { day: 'дням', week: 'неделям', month: 'месяцам', quarter: 'кварталам' }
const title = (d: Bucket) => rangeLabel({ from: d.date, to: d.end })
const Chart = memo(function Chart({
  series,
  width,
  unit,
  share,
}: {
  series: Bucket[]
  width: number
  unit: Unit
  share: boolean
}) {
  const n = series.length
  const { interval, inset, step } = trendScale(n, width)
  const x = (i: number) => interval * (i + 0.5)
  const bar = Math.min(42, interval * 0.62)
  const peak = Math.max(1, ...series.map(totalRatings))
  const top = share ? 6 : 25
  const base = top + (share ? 92 : 156)
  const height = base + (share ? 34 : 2)
  const y = (value: number) => base - (value * (base - top)) / peak
  const digits = number(peak).length
  const vertical = interval < digits * 6.4 + 1
  const labelSize = vertical
    ? Math.min(10, interval * 0.8)
    : Math.min(13, Math.floor(((interval - 2) / digits) * 1.57))
  return (
    <svg className="chart" viewBox={-inset + ' 0 ' + width + ' ' + height} aria-hidden="true">
      {share
        ? shareBands(series, interval, top, base).map((band) => (
            <g key={band.start} data-from={band.start} data-to={band.end} className="shareBand">
              <path className="negative" d={band.negative} />
              <path className="neutral" d={band.neutral} />
              <path className="positive" d={band.positive} />
            </g>
          ))
        : series.map((d, i) => {
            if (!d.hasData) return null
            const total = totalRatings(d)
            let sum = 0
            const labelY = y(total) - (vertical ? 4 : 7)
            return (
              <g className="columns" key={d.date} transform={'translate(' + x(i) + ' 0)'}>
                <g className="barStack">
                  {tones.map((t) => {
                    const bottom = y(sum)
                    sum += d[t]
                    const size = bottom - y(sum)
                    return (
                      d[t] > 0 && (
                        <rect key={t} className={t} x={-bar / 2} width={bar} y={y(sum)} height={size} />
                      )
                    )
                  })}
                </g>
                <text
                  className="value"
                  textAnchor={vertical ? 'start' : 'middle'}
                  style={{ fontSize: labelSize }}
                  transform={
                    'translate(' + (vertical ? 3 : 0) + ' ' + labelY + ')' + (vertical ? ' rotate(-90)' : '')
                  }
                >
                  {number(total)}
                </text>
              </g>
            )
          })}
      {share &&
        series.map(
          (d, i) =>
            (n - 1 - i) % step === 0 && (
              <text key={d.date} className="axisLabel" x={x(i)} y={base + 25} textAnchor="middle">
                {tickLabel(d.date, unit)}
              </text>
            ),
        )}
    </svg>
  )
})

export function Trend({ days }: { days: Day[] }) {
  const card = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(990)
  useLayoutEffect(() => {
    const node = card.current!
    const measure = () => setWidth(Math.max(1, node.clientWidth))
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(node)
    return () => observer.disconnect()
  }, [])
  const [zoom, zoomTo] = useState<Bucket | null>(null)
  const visible = useMemo(
    () => (zoom ? days.filter((d) => d.date >= zoom.date && d.date <= zoom.end) : throughLastData(days)),
    [days, zoom],
  )
  const unit = unitFor(visible.length, width)
  const series = useMemo(() => groupDays(visible, unit), [visible, unit])
  const gaps: { start: number; end: number }[] = []
  series.forEach((d, i) => {
    if (d.hasData) return
    const last = gaps.at(-1)
    if (last && last.end === i - 1) last.end = i
    else gaps.push({ start: i, end: i })
  })
  const gap = gaps.length === 1 ? gaps[0] : null
  return (
    <section className="counts">
      <div className="row trendHeader">
        <h2>Динамика по {units[unit]}</h2>
        <div className="keys">
          {tones.map((t) => (
            <Key key={t} kind={t}>
              {labels[t]}
            </Key>
          ))}
        </div>
      </div>
      {zoom && (
        <div className="trendZoom">
          <button className="link" onClick={() => zoomTo(null)}>
            ← Весь период
          </button>
          <span>{title(zoom)}</span>
        </div>
      )}
      <button className="skip" onClick={() => document.getElementById('topic-table')?.focus()}>
        К таблице тем
      </button>
      <div ref={card} className="trendArea">
        <Plot zoomTo={zoomTo} key={unit + (zoom?.date ?? '')} series={series} unit={unit} width={width} />
      </div>
      {gaps.length > 0 && (
        <p className="trendNote">
          <svg
            width="15"
            height="15"
            viewBox="0 0 16 16"
            aria-hidden="true"
            fill="none"
            stroke="currentColor"
          >
            <circle cx="8" cy="8" r="6.4" />
            <path d="M8 7.5v3.4M8 5v.1" strokeWidth="1.5" strokeLinecap="round" />
          </svg>
          {gap
            ? 'Нет загруженных отзывов за период ' +
              rangeLabel({ from: series[gap.start].date, to: series[gap.end].end }) +
              '.'
            : 'Пропуски на графике показывают периоды без загруженных отзывов.'}
        </p>
      )}
      {unit !== 'day' && <p className="trendNote">Выберите столбец, чтобы посмотреть период подробнее.</p>}
    </section>
  )
}

const percent = new Intl.NumberFormat('ru-RU', { style: 'percent', maximumFractionDigits: 1 })
const ratingLabel = (n: number) => number(n) + ' ' + words(n, 'оценка', 'оценки', 'оценок')

function Plot({
  series,
  unit,
  width,
  zoomTo,
}: {
  zoomTo: (d: Bucket) => void
  series: Bucket[]
  unit: Unit
  width: number
}) {
  const [active, setActive] = useState<{ index: number; share: boolean } | null>(null)
  const [focusDay, setFocusDay] = useState(0)

  const { interval, inset } = trendScale(series.length, width)
  const tip = active && series[active.index]
  const total = tip ? totalRatings(tip) : 0
  return (
    <div
      className="trendGrid"
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget)) setActive(null)
      }}
      onKeyDown={(e) => {
        if (e.key === 'Escape') setActive(null)
      }}
    >
      {[false, true].map((share) => {
        return (
          <div key={String(share)} className="trendPanel">
            <h3>{share ? 'Доли тональностей, %' : 'Количество оценок'}</h3>
            <div
              className="plot"
              data-unit={unit}
              aria-hidden={share || undefined}
              onPointerLeave={(e) => {
                if (e.pointerType === 'mouse') setActive(null)
              }}
            >
              <Chart series={series} unit={unit} width={width} share={share} />
              {series.map((d, i) => {
                const props = {
                  style: { left: inset + i * interval, width: interval },
                  onPointerEnter: (e: React.PointerEvent) => {
                    if (e.pointerType === 'mouse') setActive({ index: i, share })
                  },
                  onClick: () => (unit === 'day' || !d.hasData ? setActive({ index: i, share }) : zoomTo(d)),
                }
                if (share) return <span key={d.date} className="areaHit" {...props} />
                const n = totalRatings(d)
                return (
                  <button
                    type="button"
                    className="hit"
                    key={d.date}
                    {...props}
                    tabIndex={i === focusDay ? 0 : -1}
                    aria-label={[
                      title(d),
                      reviews(d.reviews),
                      ...tones.map(
                        (t) => labels[t] + ' ' + d[t] + (n ? ' (' + percent.format(d[t] / n) + ')' : ''),
                      ),
                      d.hasData ? ratingLabel(n) : 'Нет данных',
                      ...(unit === 'day' || !d.hasData ? [] : ['Показать подробнее']),
                    ].join(', ')}
                    onFocus={() => {
                      setFocusDay(i)
                      setActive({ index: i, share })
                    }}
                    onKeyDown={(e) => {
                      const next =
                        e.key === 'Home'
                          ? 0
                          : e.key === 'End'
                            ? series.length - 1
                            : e.key === 'ArrowLeft'
                              ? i - 1
                              : e.key === 'ArrowRight'
                                ? i + 1
                                : null
                      if (next !== null) {
                        e.preventDefault()
                        e.currentTarget.parentElement
                          ?.querySelectorAll<HTMLButtonElement>('.hit')
                          [next]?.focus()
                      }
                    }}
                  />
                )
              })}
              {active && tip && (
                <>
                  <span className="trendCursor" style={{ left: inset + (active.index + 0.5) * interval }} />
                  {active.share === share && (
                    <span
                      aria-hidden="true"
                      className="tip"
                      style={{
                        left:
                          'clamp(0px, ' +
                          (inset + (active.index + 0.5) * interval) +
                          'px ' +
                          (active.index < series.length / 2 ? '+ 18px' : '- 18px - var(--tip-width)') +
                          ', 100% - var(--tip-width))',
                      }}
                    >
                      <b>{title(tip)}</b>
                      {tip.hasData ? (
                        <>
                          <span className="trendSummary">
                            {ratingLabel(total)} · {reviews(tip.reviews)}
                          </span>
                          {tones.map((t) => (
                            <span className="trendBreakdown" key={t}>
                              <Key kind={t}>{labels[t]}</Key>
                              <strong>{number(tip[t])}</strong>
                              <span>{total ? percent.format(tip[t] / total) : '—'}</span>
                            </span>
                          ))}
                        </>
                      ) : (
                        'Нет данных'
                      )}
                    </span>
                  )}
                </>
              )}
            </div>
          </div>
        )
      })}
    </div>
  )
}
