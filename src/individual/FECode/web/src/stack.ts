import type { Bucket, Unit } from './period.ts'

const months = ['янв', 'фев', 'мар', 'апр', 'май', 'июн', 'июл', 'авг', 'сен', 'окт', 'ноя', 'дек']

export function tickLabel(date: string, unit: Unit) {
  const month = Number(date.slice(5, 7))
  const year = date.slice(2, 4)
  if (unit === 'quarter') return Math.ceil(month / 3) + ' кв. ' + year
  const name = months[month - 1]
  return unit === 'month' ? name + ' ' + year : Number(date.slice(8)) + ' ' + name
}

// Leave half a label at each edge. Count back from the last bucket by a fixed
// number of slots so the rightmost date is visible without an uneven final gap.
export function trendScale(count: number, width: number) {
  if (count <= 1) return { interval: width, inset: 0, step: 1 }
  const interval = Math.min(width / count, Math.max(1, width - 52) / (count - 1))
  const inset = (width - count * interval) / 2
  const spacing = width < 500 ? 58 : 76
  const step = Math.min(count - 1, Math.ceil(spacing / interval))
  return { interval, inset, step }
}

export const totalRatings = (d: Bucket) => d.positive + d.neutral + d.negative

// Never interpolate across missing dates or periods with no ratings.
export function shareBands(series: Bucket[], interval: number, top: number, base: number) {
  const bands = []
  for (let start = 0; start < series.length; start++) {
    if (!totalRatings(series[start])) continue
    let end = start
    while (end + 1 < series.length && totalRatings(series[end + 1])) end++
    const left = start * interval,
      right = (end + 1) * interval
    const boundary = (count: (d: Bucket) => number) => {
      const y = (d: Bucket) => base - ((base - top) * count(d)) / totalRatings(d)
      let previous = y(series[start])
      let path = 'M' + left + ' ' + base + 'V' + previous + 'H' + (left + interval / 2)
      for (let i = start + 1; i <= end; i++) {
        const next = y(series[i])
        // Matching horizontal tangents keep both boundaries ordered.
        path += `C${(i - 0.1) * interval} ${previous} ${(i + 0.1) * interval} ${next} ${(i + 0.5) * interval} ${next}`
        previous = next
      }
      return path + 'H' + right + 'V' + base + 'Z'
    }
    const lower = boundary((d) => d.positive)
    const upper = boundary((d) => d.positive + d.neutral)
    bands.push({
      start,
      end,
      negative: `M${left} ${top}H${right}V${base}H${left}Z`,
      neutral: upper,
      positive: lower,
    })
    start = end
  }
  return bands
}
