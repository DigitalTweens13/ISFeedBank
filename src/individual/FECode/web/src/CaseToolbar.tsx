import { useState } from 'react'
import {
  caseFields,
  caseLabels,
  fieldKeys,
  type CaseSelection,
  type CaseField,
  type caseRegistry,
} from '../mobile/caseRegistry.ts'
import { number, words } from './model.ts'
import { orderOptions, type Order } from '../mobile/owner.ts'
import { Icon } from './ui.tsx'

export function CaseToolbar({
  selection,
  multipleOwners,
  options,
  term,
  setTerm,
  count,
  order,
  change,
  reset,
  raised,
}: {
  selection: CaseSelection
  multipleOwners: boolean
  options: ReturnType<typeof caseRegistry>['options']
  term: string
  setTerm: (value: string) => void
  count: number
  order: Order
  change: (key: string, value: string) => void
  reset: () => void
  raised: boolean
}) {
  const [open, toggle] = useState(false)
  const grouped = raised && selection.focus !== 'late'
  const selected = fieldKeys.filter((key) => selection[key] && !(grouped && key === 'focus'))
  function field(key: CaseField) {
    const value = selection[key] ?? ''
    const labels = caseLabels[key]
    const choices = Object.keys(labels).filter((v) => options[key].has(v) || v === value)
    return (
      <label key={key} className={value ? 'active' : ''}>
        {caseFields[key]}
        <span>
          <select
            name={key}
            aria-label={caseFields[key]}
            value={value}
            disabled={!choices.length}
            onChange={(e) => change(key, e.target.value)}
          >
            <option value="">Все</option>
            {choices.map((v) => (
              <option key={v} value={v}>
                {labels[v]}
              </option>
            ))}
          </select>
          <Icon id="down" />
        </span>
      </label>
    )
  }
  return (
    <div className="caseToolbar">
      <div className="caseToolbarRow">
        <h2 aria-live="polite">
          {number(count)} {words(count, 'обращение', 'обращения', 'обращений')}
        </h2>
        <label className="registrySearch">
          <Icon id="search" />
          <input
            type="search"
            autoComplete="off"
            aria-label="Поиск по номеру, фрагменту или владельцу"
            placeholder="Номер, текст или владелец"
            value={term}
            onChange={(e) => setTerm(e.target.value)}
          />
        </label>
        <button
          className="toggleCaseFilters"
          type="button"
          aria-expanded={open}
          aria-controls="case-options"
          onClick={() => toggle(!open)}
        >
          <Icon id="sliders" />
          Фильтры
        </button>
        <label className="caseOrder">
          <Icon id="sort" />
          <select
            aria-label="Порядок обращений"
            value={order}
            onChange={(e) => change('order', e.target.value === 'urgent' ? '' : e.target.value)}
          >
            {Object.entries(orderOptions).map(([v, label]) => (
              <option key={v} value={v}>
                {label}
              </option>
            ))}
          </select>
        </label>
      </div>
      {raised && (
        <div className="escalationScope" role="group" aria-label="Первая реакция по эскалациям">
          {['', 'waiting', 'answered'].map((value) => (
            <button
              type="button"
              key={value}
              aria-pressed={(selection.focus ?? '') === value}
              onClick={() => change('focus', value)}
            >
              {value ? caseLabels.focus[value] : 'Все'}
            </button>
          ))}
        </div>
      )}
      <div hidden={!open} id="case-options">
        <div role="group" aria-label="Фильтры обращений" className="caseOptions">
          {field('status')}
          {!grouped && field('focus')}
          {!raised && field('flag')}
          {multipleOwners && field('mine')}
        </div>
      </div>
      {(selected.length > 0 || term) && (
        <div className="caseChips">
          {selected
            .filter((key) => !open || (key === 'mine' && !multipleOwners))
            .map((key) => {
              const text = caseLabels[key][selection[key]!]
              return (
                <button
                  type="button"
                  key={key}
                  aria-label={'Убрать фильтр «' + text + '»'}
                  onClick={() => change(key, '')}
                >
                  {text}
                  <Icon id="close" />
                </button>
              )
            })}
          {(open || term || selected.length > 1) && (
            <button type="button" className="clearCases" onClick={reset}>
              Сбросить
            </button>
          )}
        </div>
      )}
    </div>
  )
}
