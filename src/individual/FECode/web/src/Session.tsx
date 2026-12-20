import { useRef, useState, useLayoutEffect } from 'react'
import { directionIds, directions, type Direction, type Role } from '../mobile/flow.ts'
import { rememberBatch } from './batch.ts'
import { live } from './source.ts'
import { Icon, useDisclosure } from './ui.tsx'
export type Session = { role: Role | 'cx_analyst' | 'admin'; direction: Direction }
export const names = {
  cx_analyst: 'Аналитик',
  product_owner: 'Владелец продукта',
  head_of_direction: 'Руководитель',
  admin: 'Администратор',
}
const hints = {
  cx_analyst: 'Отзывы, загрузка и отчёты',
  product_owner: 'Обращения и первая реакция',
  head_of_direction: 'Сроки и эскалации',
  admin: 'Темы, владельцы и нормативы',
}
export function Account({
  logout,
  role,
  direction,
}: {
  logout: (switchRole?: boolean) => void
  role: Session['role']
  direction?: Direction
}) {
  const menu = useDisclosure()
  return (
    <details ref={menu} className="accountMenu">
      <summary className="account" aria-label={'Профиль · ' + names[role]}>
        <Icon id="person" />
        <span>
          {names[role]}
          {direction && <small>{directions[direction]}</small>}
        </span>
        <Icon id="down" />
      </summary>
      <div>
        <strong>{names[role]}</strong>
        <small>
          {live ? 'Локальный API' : 'Деморежим'} · {hints[role]}
        </small>
        <button
          onClick={() => {
            if (menu.current) menu.current.open = false
            logout(true)
          }}
        >
          Сменить роль
        </button>
        {live && direction && (
          <a
            className="mobileLink"
            href={'./mobile/?' + new URLSearchParams({ role, direction })}
            target="_blank"
            rel="noopener"
            onClick={() => {
              if (menu.current) menu.current.open = false
            }}
          >
            Мобильная версия <Icon id="diagonal" />
          </a>
        )}
        <button className="signOut" onClick={() => logout()}>
          Выйти
        </button>
      </div>
    </details>
  )
}
// Reload uses a demonstration profile. Never persist tokens, reviews or drafts.
export function restoredProfile(): Session | null {
  if (
    !live ||
    !location.hash ||
    location.hash === '#login' ||
    (performance.getEntriesByType('navigation')[0] as PerformanceNavigationTiming | undefined)?.type !==
      'reload'
  )
    return null
  try {
    const saved = JSON.parse(sessionStorage.getItem('isfeed.profile') ?? 'null')
    if (saved && Object.hasOwn(names, saved.role) && directionIds.includes(saved.direction))
      return { role: saved.role, direction: saved.direction }
  } catch {
    /* Storage is optional for local previews. */
  }
  return null
}
export function rememberProfile(profile: Session | null) {
  if (!live) return
  if (profile?.role !== 'cx_analyst') rememberBatch('')
  try {
    if (profile) sessionStorage.setItem('isfeed.profile', JSON.stringify(profile))
    else sessionStorage.removeItem('isfeed.profile')
  } catch {
    /* The in-memory session remains available. */
  }
}

type Scenario = Session & { denied: boolean }
const defaultScenario: Scenario = { role: 'cx_analyst', direction: 'cards', denied: false }

export function DemoProfile({
  scenario,
  onChange,
  initiallyOpen,
  onDismiss,
}: {
  initiallyOpen: boolean
  onDismiss?: () => void
  scenario: Scenario
  onChange: (s: Scenario) => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [draft, setDraft] = useState(scenario)
  useLayoutEffect(() => {
    if (initiallyOpen) dialog.current?.showModal()
  }, [initiallyOpen])
  const scoped = draft.role === 'product_owner' || draft.role === 'head_of_direction'
  return (
    <>
      {!onDismiss && (
        <button
          className="demoProfile"
          aria-haspopup="dialog"
          aria-label="Настроить деморежим"
          onClick={() => {
            setDraft(scenario)
            dialog.current?.showModal()
          }}
        >
          <svg
            aria-hidden="true"
            width="17"
            height="17"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.8"
            strokeLinecap="round"
          >
            <path d="M3 7h3m5 0h10M3 17h10m5 0h3" />
            <circle cx="8.5" cy="7" r="2.5" />
            <circle cx="15.5" cy="17" r="2.5" />
          </svg>
          {live ? 'Стенд API' : 'Демо'}
          <span>{scenario.denied ? 'Нет доступа' : names[scenario.role]}</span>
          <Icon id="down" />
        </button>
      )}
      <dialog onClose={onDismiss} className="demoDialog" ref={dialog} aria-labelledby="scenario-title">
        <div className="row">
          <h2 id="scenario-title">{onDismiss ? 'Сменить роль' : 'Деморежим'}</h2>
          <button className="close" aria-label="Закрыть" onClick={() => dialog.current?.close()}>
            <Icon id="close" />
          </button>
        </div>
        <p>
          {live
            ? 'Данные загружаются из локального API. Вход через банк имитируется.'
            : 'Для демонстрации используются учебные данные. Вход через банк имитируется.'}
        </p>
        <form
          onSubmit={(e) => {
            e.preventDefault()
            onChange(draft)
            dialog.current?.close()
          }}
        >
          <fieldset disabled={draft.denied}>
            <legend className="sr">Роль для демонстрации</legend>
            {(Object.keys(names) as Session['role'][]).map((k) => (
              <label key={k} className="roleChoice">
                <input
                  type="radio"
                  name="role"
                  value={k}
                  checked={draft.role === k}
                  onChange={() => setDraft({ ...draft, role: k })}
                />
                <span>
                  <strong>{names[k]}</strong>
                  <small>{hints[k]}</small>
                </span>
              </label>
            ))}
          </fieldset>
          {scoped && !draft.denied && (
            <label className="field">
              Направление
              <select
                value={draft.direction}
                onChange={(e) => setDraft({ ...draft, direction: e.target.value as Direction })}
              >
                {directionIds.map((id) => (
                  <option key={id} value={id}>
                    {directions[id]}
                  </option>
                ))}
              </select>
            </label>
          )}
          {!onDismiss && (
            <label className="toggle">
              <input
                type="checkbox"
                checked={draft.denied}
                onChange={(e) => setDraft({ ...draft, denied: e.target.checked })}
              />
              Показать отказ в доступе
            </label>
          )}
          <button className="primary" type="submit">
            Применить
          </button>
        </form>
      </dialog>
    </>
  )
}

const background = (
  <svg className="signInFlow" viewBox="0 0 1440 600" aria-hidden="true" preserveAspectRatio="none">
    <defs>
      <linearGradient id="tide" x1="0" x2="1" y1="0" y2="0">
        <stop stopColor="#518bff" stopOpacity=".73" />
        <stop offset=".48" stopColor="#7cc8ff" stopOpacity=".28" />
        <stop offset="1" stopColor="#3477fa" stopOpacity=".8" />
      </linearGradient>
      <linearGradient id="wash" x1="0" x2=".05" y1="0" y2="1">
        <stop stopColor="#8fc2ff" stopOpacity=".42" />
        <stop offset="1" stopColor="#c4ddff" stopOpacity="0" />
      </linearGradient>
    </defs>
    <path fill="url(#wash)" d="M0 204C360 362 450 620 820 440S1280 94 1440 125V600H0Z" />
    <g stroke="url(#tide)" fill="none" strokeWidth=".8" opacity=".44">
      {Array.from({ length: 42 }, (_, i) => (
        <path
          key={i}
          d={`M-8 ${120 + i * 8} C 320 ${226 + i * 12}, 488 ${652 - i * 6}, 835 ${442 + i * 3} S 1270 ${118 + i * 13}, 1448 ${105 + i * 7}`}
        />
      ))}
    </g>
  </svg>
)

function Pass() {
  return (
    <svg aria-hidden="true" className="staffPass" viewBox="0 0 104 90" fill="none">
      <defs>
        <linearGradient id="pass" x1=".2" y1="0" x2=".7" y2="1">
          <stop stopColor="#518cff" />
          <stop offset="1" stopColor="#1443bd" />
        </linearGradient>
        <linearGradient id="passGlass" x1="0" y1="0" x2="1" y2="1">
          <stop stopColor="#ecf8ff" stopOpacity=".96" />
          <stop offset="1" stopColor="#94c7ff" stopOpacity=".78" />
        </linearGradient>
      </defs>
      <g transform="rotate(-13 46 46)">
        <rect x="10" y="13" width="72" height="51" rx="11" fill="url(#pass)" />
        <path d="M21 25h20" stroke="#fff" strokeWidth="3" strokeOpacity=".76" strokeLinecap="round" />
      </g>
      <g transform="rotate(8 57 53)">
        <rect
          x="20"
          y="26"
          width="74"
          height="52"
          rx="11.5"
          fill="url(#passGlass)"
          stroke="#fff"
          strokeWidth="1.5"
        />
        <circle cx="41" cy="46" r="6" fill="#2157d4" />
        <path d="M30 64a11 10 0 0122 0z" fill="#2157d4" />
        <path
          d="M61 46h20m-20 10h13"
          stroke="#3064d8"
          strokeWidth="3.5"
          strokeLinecap="round"
          opacity=".82"
        />
      </g>
    </svg>
  )
}

export function SignIn({ enter }: { enter: (s: Session) => void }) {
  const [scenario, configure] = useState(defaultScenario)
  const [denied, setDenied] = useState(false)
  return (
    <main className="signIn">
      {background}
      <div className="signInTop">
        <div className="brand">
          <img alt="" src="./logo.svg" width="35" height="35" />
          ISFeedBank
        </div>
        <DemoProfile
          initiallyOpen={false}
          scenario={scenario}
          onChange={(s) => {
            configure(s)
            setDenied(false)
          }}
        />
      </div>
      <div className="signInCenter">
        <section className="entryCard">
          <Pass />
          <h1>Вход для сотрудников</h1>
          <p>
            Используйте корпоративную
            <br />
            учётную запись банка
          </p>
          <button
            className="primary bankSignIn"
            onClick={() => {
              if (scenario.denied) {
                setDenied(true)
                return
              }
              enter({ role: scenario.role, direction: scenario.direction })
            }}
          >
            Войти через систему банка <Icon id="arrow" />
          </button>
          {denied && (
            <p role="alert">
              У этой учётной записи нет доступа к ISFeedBank. Обратитесь к администратору.
            </p>
          )}
          <details className="entryHelp">
            <summary>Не получается войти?</summary>
            <p>
              Проверьте, что выбрали рабочую учётную запись. Если доступа нет, попросите администратора
              проверить назначенную роль.
            </p>
          </details>
        </section>
      </div>
      <p className="demoNotice">{live ? 'Локальный API' : 'Деморежим'} · Вход без подключения к банку</p>
    </main>
  )
}
