import { useLayoutEffect, useRef, useSyncExternalStore, type ReactNode } from 'react'
import {
  directions,
  directionIds,
  overdue,
  shortId,
  stamp,
  statuses,
  type Route,
  type Ticket,
  type Profile,
} from '../mobile/flow.ts'
import { controlSummary, ownerLabel } from '../mobile/control.ts'
import { number } from './model.ts'
import { isWaiting, remaining } from '../mobile/owner.ts'
import { Icon } from './ui.tsx'

export const analystPages = {
  overview: 'Аналитика · Отзывы клиентов',
  reviews: 'Отзывы',
  upload: 'Загрузка',
  reports: 'Аналитика · Обработка обращений',
}
export const casePages = { desk: 'Обзор', cases: 'Обращения', escalations: 'Эскалации' }
export const adminPages = { routes: 'Направления', settings: 'Реестр тем' }

// Filters replace the current URL. The browser only fires hashchange for navigation.
export function replaceHash(hash: string) {
  window.history.replaceState(null, '', hash)
  window.dispatchEvent(new Event('desk-filter'))
}
function subscribe(fn: () => void) {
  window.addEventListener('popstate', fn)
  window.addEventListener('hashchange', fn)
  window.addEventListener('desk-filter', fn)
  return () => {
    window.removeEventListener('popstate', fn)
    window.removeEventListener('hashchange', fn)
    window.removeEventListener('desk-filter', fn)
  }
}
export function useSearchKey() {
  return useSyncExternalStore(subscribe, () => window.history.state?.searchId ?? '')
}
export function useLocationHash() {
  return useSyncExternalStore(subscribe, () => location.hash)
}

export function DeskPage({
  page,
  title,
  children,
}: {
  page: string
  title: string
  children: ReactNode
}) {
  const main = useRef<HTMLElement>(null)
  const back = useRef<{ hash: string; row: string; y: number; event?: string } | null>(null)
  useLayoutEffect(() => {
    document.title = title + ' · ISFeedBank'
    const saved = back.current
    if (saved && location.hash === saved.hash && main.current) {
      back.current = null
      const row = Array.from(
        main.current.querySelectorAll<HTMLAnchorElement>('.caseRow, .events a, .priority'),
      ).find((a) => a.hash === saved.row && a.dataset.event === saved.event)
      if (row) {
        row.focus({ preventScroll: true })
        window.scrollTo(0, saved.y)
        return
      }
    }
    main.current?.focus({ preventScroll: true })
    window.scrollTo(0, 0)
  }, [page, title])
  return (
    <main
      id="main-content"
      className="wrap workspace"
      ref={main}
      tabIndex={-1}
      onClickCapture={(e) => {
        if (e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return
        const row = (e.target as Element).closest<HTMLAnchorElement>('.caseRow, .events a, .priority')
        if (row)
          back.current = {
            hash: location.hash,
            row: row.hash,
            y: window.scrollY,
            event: row.dataset.event,
          }
      }}
    >
      <div className="page">{children}</div>
    </main>
  )
}

function eventList(items: Ticket[]) {
  return items
    .flatMap((c) => {
      const history = c.history?.length
        ? c.history
            .filter((e) => e.to_status !== e.from_status)
            .slice()
            .reverse()
        : (c.recent_events ?? [
            { at: c.created_at, to_status: 'new' as const },
            { at: c.escalated_at, to_status: 'escalated' as const },
            { at: c.first_reaction_at, to_status: 'in_progress' as const },
            { at: c.closed_at, to_status: 'closed' as const },
          ])
      return history.flatMap((e) =>
        e.at ? [{ id: c.case_id, at: e.at, state: e.to_status, preview: c.preview }] : [],
      )
    })
    .sort((a, b) => Date.parse(b.at) - Date.parse(a.at))
    .slice(0, 4)
}

const detailLink = (id: string) => '#desk?id=' + encodeURIComponent(id)
export function Overview({ items, profile, now }: { items: Ticket[]; profile: Profile; now: number }) {
  const head = profile.role === 'head_of_direction'
  const { waiting, late, active } = controlSummary(items, now)
  const recent = eventList(items)
  const current =
    !head && !waiting.length
      ? items.filter((c) => c.status === 'in_progress' || c.status === 'on_review')
      : []
  const recentCases = !waiting.length && !current.length && items.length > 0
  const priorities = recentCases
    ? [...items].sort(
        (a, b) =>
          Date.parse(b.closed_at ?? b.first_reaction_at ?? b.created_at) -
          Date.parse(a.closed_at ?? a.first_reaction_at ?? a.created_at),
      )
    : current.length
      ? current
      : waiting
  const stats = head
    ? ([
        ['Ждут реакции', waiting.length, 'clock', '#cases?focus=waiting'],
        ['Из них просрочено', late.length, 'timer', '#cases?focus=late'],
        ['Активные эскалации', active.length, 'flag', '#escalations?focus=waiting'],
        ['Все обращения', items.length, 'inbox', '#cases'],
      ] as const)
    : ([
        ['Ждут реакции', waiting.length, 'inbox', '#cases?mine=yes&focus=waiting'],
        ['Просрочены', late.length, 'timer', '#cases?mine=yes&focus=late'],
        [
          'В работе',
          items.filter((c) => c.status === 'in_progress').length,
          'work',
          '#cases?mine=yes&status=in_progress',
        ],
        [
          'На проверке',
          items.filter((c) => c.status === 'on_review').length,
          'clock',
          '#cases?mine=yes&status=on_review',
        ],
      ] as const)
  const queueUrl = head
    ? waiting.length
      ? '#cases?focus=waiting'
      : '#cases'
    : '#cases?mine=yes' + (waiting.length ? '&focus=waiting' : current.length ? '&status=active' : '')
  return (
    <>
      <div className="row title deskTitle">
        <h1>{head ? directions[profile.direction] : 'Мои обращения'}</h1>
        <span>
          <Icon id={head ? 'calendar' : routeIcons[profile.direction]} />
          {!head && directions[profile.direction]}
          {head &&
            new Date(now).toLocaleDateString('ru-RU', {
              weekday: 'long',
              day: 'numeric',
              month: 'long',
            })}
        </span>
      </div>
      <div className="deskStats">
        {stats.map(([title, count, icon, href]) => (
          <a key={title} href={href}>
            <span>
              <Icon id={icon} />
              {title}
            </span>
            <strong>{number(count)}</strong>
            <Icon id="diagonal" />
          </a>
        ))}
      </div>
      <div className="deskPanels">
        <section>
          <div className="row">
            <h2>
              {recentCases
                ? 'Недавние обращения'
                : current.length
                  ? 'В работе и на проверке'
                  : late.length
                    ? 'Сроки первой реакции'
                    : 'Ближайшие сроки'}
            </h2>
            <a className="link" href={queueUrl}>
              Все <Icon id="arrow" />
            </a>
          </div>
          {!items.length && (
            <p className="note">
              {head ? 'В этом направлении пока нет обращений.' : 'Вам пока не назначили обращений.'}
            </p>
          )}
          {priorities.slice(0, 4).map((c) => (
            <a key={c.case_id} className="priority" href={detailLink(c.case_id)}>
              <div className="row">
                <strong>№ {shortId(c.case_id)}</strong>
                <span className={overdue(c, now) ? 'urgent' : ''}>
                  <Icon id="clock" />
                  {isWaiting(c) ? (remaining(c, now) ?? 'Срок не назначен') : statuses[c.status]}
                </span>
              </div>
              <p>{c.preview || c.review_text || statuses[c.status] + ' · ' + directions[c.direction]}</p>
              <small>
                {head && ownerLabel(c.owner_id, c.direction) + ' · '}
                {isWaiting(c) && c.due_at
                  ? (head ? 'Срок реакции · ' : 'Взять в работу до ') + stamp(c.due_at)
                  : 'Создано · ' + stamp(c.created_at)}
                {head && c.status === 'escalated' && ' · Эскалировано'}
              </small>
            </a>
          ))}
        </section>
        <section>
          <h2>Последние события</h2>
          {!recent.length && <p className="note">Здесь появятся изменения по обращениям.</p>}
          <ol className="events">
            {recent.map(({ id, state, at, preview }, i) => (
              <li key={id + at + i}>
                <a href={detailLink(id)} data-event={at + state}>
                  <span>
                    № {shortId(id)} · {statuses[state]}
                  </span>
                  {preview && <small className="eventPreview">{preview}</small>}
                  <small>{stamp(at)}</small>
                </a>
              </li>
            ))}
          </ol>
        </section>
      </div>
    </>
  )
}

export const routeIcons = {
  cards: 'card',
  mobile_app: 'phone',
  mortgage: 'house',
  branches: 'bank',
} as const
export function RouteOverview({ routes }: { routes: Route[] }) {
  return (
    <>
      <div className="row title deskTitle">
        <h1>Направления</h1>
      </div>
      <div className="routeTable">
        <table aria-label="Маршруты по направлениям">
          <thead>
            <tr>
              <th scope="col">Направление</th>
              <th scope="col">Тема</th>
              <th scope="col">Владелец</th>
              <th scope="col">Срок первой реакции</th>
              <th scope="col">Автосоздание</th>
              <th scope="col" aria-label="Настройка маршрута" />
            </tr>
          </thead>
          <tbody>
            {directionIds.map((dir) => {
              const route = routes.find((r) => r.allowed_direction === dir)
              return (
                <tr key={dir}>
                  <th scope="row">
                    <div className="routeName">
                      <span>
                        <Icon id={routeIcons[dir]} />
                      </span>
                      {directions[dir]}
                    </div>
                  </th>
                  {route ? (
                    <>
                      <td>{route.name}</td>
                      <td>{route.owner_id || 'Не назначен'}</td>
                      <td>{route.reaction_hours} ч</td>
                      <td>
                        <span className={'routeStatus' + (route.auto_create_case ? ' enabled' : '')}>
                          {route.auto_create_case ? 'Вкл.' : 'Выкл.'}
                        </span>
                      </td>
                      <td>
                        <a
                          className="link"
                          aria-label={'Настроить маршрут — ' + directions[dir]}
                          href={'#settings?topic=' + encodeURIComponent(route.topic_id)}
                        >
                          Настроить <Icon id="right" />
                        </a>
                      </td>
                    </>
                  ) : (
                    <td colSpan={5}>Нет данных</td>
                  )}
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </>
  )
}
