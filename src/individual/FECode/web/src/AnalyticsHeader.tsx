import type { ReactNode } from 'react'
import { Icon, href, rangeLabel } from './ui.tsx'
import type { Filter } from './model.ts'
import type { Range } from './period.ts'
import { live } from './source.ts'
import { csv } from './report.ts'

export function AnalyticsHeader({
  active,
  filter,
  caseParams,
  range,
  rows,
  children,
}: {
  active: 'overview' | 'reports'
  filter?: Filter
  caseParams: Record<string, string>
  range: Range
  rows?: (string | number)[][]
  children: ReactNode
}) {
  const cases = active === 'reports'
  const label = (
    <>
      Выгрузить отчёт <Icon id="download" />
    </>
  )
  return (
    <>
      <div className="row title insightTitle">
        <h1>Аналитика</h1>
        {rows ? (
          <a
            className="primary exportReport"
            title={'Скачать CSV · ' + rangeLabel(range)}
            download={
              (live ? '' : 'demo-') +
              (cases ? 'cases-' : 'reviews-') +
              range.from +
              '-' +
              range.to +
              '.csv'
            }
            href={'data:text/csv;charset=utf-8,' + encodeURIComponent(csv(rows))}
          >
            {label}
          </a>
        ) : (
          <button className="primary exportReport" disabled>
            {label}
          </button>
        )}
      </div>
      <div className="row insightControls">
        <div role="navigation" aria-label="Вкладки аналитики" className="analyticsTabs">
          <a aria-current={!cases ? 'page' : undefined} href={href('overview', filter, caseParams)}>
            Отзывы клиентов
          </a>
          <a aria-current={cases ? 'page' : undefined} href={href('reports', filter, caseParams)}>
            Обработка обращений
          </a>
        </div>
        {children}
      </div>
    </>
  )
}
