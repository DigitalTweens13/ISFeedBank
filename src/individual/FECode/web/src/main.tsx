import { useLayoutEffect, useEffect, useMemo, useRef, useState } from 'react'
import { startSession } from '../mobile/session.ts'
import { createRoot } from 'react-dom/client'
import { dataRange, localDay, resolveRange } from './period.ts'
import { latest, summarize, type Dataset, type Filter } from './model.ts'
import { fetchDataset, sample, live, topicNames, type Snapshot } from './source.ts'
import { restoreSort, rememberSort, reviewParams, filtersForPeriod } from './registry.ts'
import { Dashboard } from './Dashboard.tsx'
import { Reviews } from './Reviews.tsx'
import { Reports } from './Processing.tsx'
import { Upload, useUpload } from './Tools.tsx'
import { href, Icon } from './ui.tsx'
import { SignIn, DemoProfile, restoredProfile, rememberProfile, type Session } from './Session.tsx'
import { Cases } from './Cases.tsx'
import { Settings } from './Settings.tsx'
import { readRoutes, readTickets, routesDemo, register } from './desk.ts'
import { mergeList, exampleTickets, type Ticket, type Route } from '../mobile/flow.ts'
import './styles.css'
import './workspace.css'
import {
  DeskPage,
  RouteOverview,
  useLocationHash,
  useSearchKey,
  replaceHash,
  analystPages,
  casePages,
  adminPages,
} from './Workspace.tsx'
import { Header } from './Navigation.tsx'
import './desk.css'
import './navigation.css'
import './continuity.css'
import './analytics.css'
import './insights.css'
import './owner.css'
import './caseToolbar.css'
import './admin.css'
function Analyst({
  logout,
  add,
  tickets,
  initial,
}: {
  initial: Dataset | null
  logout: (switchRole?: boolean) => void
  add: (entries: Dataset['entries']) => void
  tickets: Ticket[]
}) {
  const [topicSort, setTopicSort] = useState(restoreSort)
  const [searches, rememberSearch] = useState<Record<string, string>>({})
  const [incomplete, keepPartial] = useState<Snapshot | null>(null)
  const [retry, setRetry] = useState<Snapshot>()
  const hash = useLocationHash()
  const [data, setData] = useState<Snapshot | null>(initial)
  const [error, setError] = useState(''),
    [revision, setRevision] = useState(0),
    [busy, setBusy] = useState(live)
  const refresh = () => {
    setRetry(undefined)
    setRevision((i) => i + 1)
  }
  const upload = useUpload(refresh, (entries) => {
    add(entries)
    rememberSearch({})
    setData({ entries, names: topicNames })
    location.hash = href('overview', latest(entries))
  })
  const main = useRef<HTMLElement>(null)
  useEffect(() => {
    if (!live) return
    const c = new AbortController()
    setBusy(true)
    setError('')
    fetchDataset(c.signal, retry)
      .then((result) => {
        if (c.signal.aborted) return
        const partial = !!result.unavailable?.length
        keepPartial(partial ? result : null)
        setData((old) => (partial && old && !old.unavailable?.length ? old : result))
      })
      .catch((e) => {
        if (!c.signal.aborted) setError('Не удалось обновить данные. ' + e.message)
      })
      .finally(() => {
        if (!c.signal.aborted) setBusy(false)
      })
    return () => c.abort()
  }, [revision, retry])
  useEffect(() => {
    if (
      !live ||
      busy ||
      error ||
      !data?.entries.some((row) => row.status === 'queued' || row.status === 'awaiting_topics')
    )
      return
    const timer = setTimeout(() => setRevision((n) => n + 1), 1800)
    return () => clearTimeout(timer)
  }, [busy, error, data])
  const [route, query] = hash.slice(1).split('?')
  const page = Object.hasOwn(analystPages, route) ? (route as keyof typeof analystPages) : 'overview'
  const params = new URLSearchParams(query)
  const caseParams: Record<string, string> = {}
  for (const key of ['closedFrom', 'closedTo', 'casePeriod']) {
    if (params.has(key)) caseParams[key] = params.get(key)!
  }
  const available = useMemo(() => dataRange(data?.entries ?? []), [data])
  const [today, setToday] = useState(localDay)
  useEffect(() => {
    let timer: number
    function sync() {
      window.clearTimeout(timer)
      const now = new Date()
      setToday(localDay(now))
      const midnight = new Date(now)
      midnight.setHours(24, 0, 0, 0)
      timer = window.setTimeout(sync, midnight.getTime() - now.getTime() + 50)
    }
    sync()
    window.addEventListener('focus', sync)
    return () => {
      window.clearTimeout(timer)
      window.removeEventListener('focus', sync)
    }
  }, [])
  const from = params.get('from'),
    to = params.get('to'),
    period = params.get('period')
  const topic = params.get('topic') ?? ''
  const filter = useMemo<Filter>(
    () => ({
      ...(resolveRange(today, available, period, from, to) ?? latest(data?.entries ?? [])),
      topic,
    }),
    [today, available, period, from, to, topic, data],
  )
  // The registry needs every topic in the period to offer valid alternatives.
  const stats = useMemo(
    () => summarize(data?.entries ?? [], page === 'reviews' ? { ...filter, topic: '' } : filter),
    [data, filter, page],
  )
  const ids = useMemo(
    () => [
      ...new Set([
        ...(live ? [...(data?.names.keys() ?? [])] : []),
        ...(data?.entries.flatMap((r) => r.pairs.map((p) => p.topic_id)) ?? []),
        ...(topic ? [topic] : []),
      ]),
    ],
    [data, topic],
  )
  useLayoutEffect(() => {
    document.title = analystPages[page] + ' · ISFeedBank'
    if (document.activeElement?.matches('input[type="search"]')) return
    window.scrollTo(0, 0)
    main.current?.focus({ preventScroll: true })
  }, [page, params.get('p')])
  function change(f: Filter) {
    const extra: Record<string, string> = page === 'overview' ? caseParams : {}
    if (page === 'reviews' && data) {
      if (params.has('origin')) extra.origin = params.get('origin')!
      const values = reviewParams(params, data.entries)
      if (f.from !== filter.from || f.to !== filter.to) {
        const kept = filtersForPeriod(data.entries, f, values)
        f = { ...f, topic: kept.topic }
        Object.assign(extra, kept.values)
      } else Object.assign(extra, values)
    }
    const url = href(page, f, extra)
    if (page === 'reviews' && searches[searchKey]) setSearch(searches[searchKey], url)
    else location.hash = url
  }
  // Keep the text in the analyst session. History stores just an opaque reference.
  const searchKey = useSearchKey()
  function setSearch(value: string, pageUrl?: string) {
    const searchId = (!pageUrl && searchKey) || crypto.randomUUID()
    const url = new URL(location.href)
    const params = new URLSearchParams(url.hash.split('?')[1])
    params.delete('p')
    url.hash = 'reviews' + (params.size ? '?' + params : '')
    if (pageUrl) history.pushState({ searchId }, '', pageUrl)
    else history.replaceState({ ...history.state, searchId }, '', url)
    rememberSearch((old) => ({ ...old, [searchId]: value }))
    window.dispatchEvent(new Event('desk-filter'))
  }
  const partial = !!data?.unavailable?.length
  const snapshotTime = data?.readAt ? new Date(data.readAt).toLocaleString('ru-RU') : ''
  const shared = {
    filter,
    available,
    names: data?.names ?? new Map<string, string>(),
    ids,
    stats,
    change,
  }
  return (
    <>
      <Header
        role="cx_analyst"
        filter={data ? filter : undefined}
        current={page}
        busy={busy}
        refresh={refresh}
        logout={(switchRole) => {
          if (
            !upload.interrupted ||
            window.confirm('Загрузка не завершена. При выходе прогресс будет потерян. Выйти?')
          )
            logout(switchRole)
        }}
      />
      <main id="main-content" className="wrap" tabIndex={-1} ref={main}>
        {busy && (
          <p className="notice" role="status">
            Обновляем данные…
          </p>
        )}
        {error && (
          <p className="notice" role="alert">
            {error} {data ? 'Показаны данные от ' + snapshotTime + '. ' : ''}
            <button onClick={refresh}>Повторить</button>
          </p>
        )}
        {incomplete && (
          <p className="notice" role="alert">
            Не удалось прочитать задания ({incomplete.unavailable?.length}).
            {partial
              ? ' Данные неполные. Показаны только доступные отзывы. '
              : ' Показан предыдущий снимок от ' + snapshotTime + '. '}
            <button
              disabled={busy}
              onClick={() => {
                setRetry(incomplete)
                setRevision((n) => n + 1)
              }}
            >
              Повторить для недоступных
            </button>
          </p>
        )}
        {upload.interrupted && page !== 'upload' && (
          <p className="notice" role="status">
            {upload.busy ? 'Передаём отзывы' : 'Загрузка приостановлена'} · {upload.confirmed} из{' '}
            {upload.rows.length}.{' '}
            <a className="link" href={href('upload', filter)}>
              К загрузке
            </a>
          </p>
        )}
        <div className="page" key={page}>
          {page === 'upload' && (
            <a className="link back" href={href('overview', filter)}>
              <Icon id="back" />К аналитике
            </a>
          )}
          {page === 'reports' ? (
            <Reports
              revision={revision}
              tickets={tickets}
              today={today}
              filter={data || period || from || topic ? filter : undefined}
              caseParams={caseParams}
            />
          ) : page === 'upload' ? (
            <Upload upload={upload} snapshot={data?.entries ?? []} refresh={refresh} />
          ) : (
            data &&
            (page === 'reviews' ? (
              <Reviews
                {...shared}
                entries={data.entries}
                params={params}
                search={searches[searchKey] ?? ''}
                setSearch={setSearch}
              />
            ) : (
              <Dashboard
                {...shared}
                caseParams={caseParams}
                exportReady={!busy && !error && !incomplete && !partial}
                partial={partial}
                sort={topicSort}
                onSort={(sort) => {
                  setTopicSort(sort)
                  rememberSort(sort)
                }}
              />
            ))
          )}
        </div>
      </main>
    </>
  )
}
function App() {
  const [initial, remember] = useState<Dataset | null>(() => (live ? null : sample()))
  const [user, login] = useState<Session | null>(restoredProfile)
  const [tickets, update] = useState<Ticket[]>(() => (live ? [] : exampleTickets()))
  const [routes, setRoutes] = useState<Route[]>(() => (live ? [] : routesDemo()))
  const [hasPending, markPending] = useState(false)
  const [actingOwner, actAs] = useState('')
  const [signedOwner, identify] = useState('')
  useLayoutEffect(() => {
    identify(actingOwner)
    if (live && user) return startSession('/api/v1', { ...user, owner: actingOwner }, identify)
  }, [user, actingOwner])
  const [revision, refresh] = useState(0),
    [busy, wait] = useState(live),
    [error, fail] = useState('')
  const currentHash = useLocationHash()
  const [savingHash, lock] = useState<string | null>(null)
  // Keep the form mounted while saving, even on browser Back.
  const [dirty, markDirty] = useState<string | null>(null)
  const drafts = useRef(new Map<string, string>())
  const [route, queryString] = currentHash.split('?')
  const legacyOwnerLink = user?.role === 'product_owner' && route === '#escalations'
  const hashValue = savingHash ?? dirty ?? currentHash
  useLayoutEffect(() => {
    if (!legacyOwnerLink) return
    const params = new URLSearchParams(queryString)
    params.set('flag', 'yes')
    replaceHash('#cases?' + params)
  }, [legacyOwnerLink, queryString])
  function allowLeave() {
    if (hasPending) {
      window.alert('Дождитесь отправки изменений. Если связь прервалась, восстановите её.')
      return false
    }
    if (
      savingHash ||
      (dirty &&
        !window.confirm(
          'Выйти без сохранения маршрута? Чтобы продолжить редактирование, нажмите «Отмена».',
        ))
    )
      return false
    markDirty(null)
    return true
  }
  useEffect(() => {
    const guard = (e: BeforeUnloadEvent) => {
      if (!dirty && !savingHash && !drafts.current.size) return
      e.preventDefault()
      e.returnValue = true
    }
    window.addEventListener('beforeunload', guard)
    return () => window.removeEventListener('beforeunload', guard)
  }, [dirty, savingHash])
  useLayoutEffect(() => {
    if (savingHash && currentHash !== savingHash) replaceHash(savingHash)
    else if (!savingHash && dirty && currentHash !== dirty && !allowLeave()) replaceHash(dirty)
  }, [currentHash, savingHash, dirty])
  const [switchFrom, chooseRole] = useState<Session | null>(null)
  function discardComments() {
    return (
      !drafts.current.size ||
      window.confirm(
        'При смене профиля или выходе неотправленные комментарии будут удалены. Продолжить?',
      )
    )
  }
  function logout(switchRole = false) {
    if (switchRole) {
      chooseRole(user)
      return
    }
    if (!allowLeave() || !discardComments()) return
    actAs('')
    drafts.current.clear()
    rememberProfile(null)
    login(null)
    location.hash = 'login'
    window.scrollTo(0, 0)
  }
  useEffect(() => {
    if (!live || !user || user.role === 'cx_analyst') return
    const c = new AbortController()
    wait(true)
    fail('')
    Promise.all([
      readRoutes(c.signal),
      user.role === 'admin' ? Promise.resolve([]) : readTickets(user.direction, c.signal),
    ])
      .then(([rs, items]) => {
        if (!c.signal.aborted) {
          setRoutes(rs)
          update((old) => (user.role === 'admin' ? [] : mergeList(old, user.direction, items)))
        }
      })
      .catch((e) => {
        if (!c.signal.aborted) fail(e.message)
      })
      .finally(() => {
        if (!c.signal.aborted) wait(false)
      })
    return () => c.abort()
  }, [user, revision])
  // A background reload must not unmount the session containing queued commands.
  const [syncError, setSyncError] = useState(false)
  useEffect(() => {
    setSyncError(false)
    if (!live || !user || user.role === 'cx_analyst' || user.role === 'admin' || busy) return
    const direction = user.direction
    let active: AbortController | undefined
    function sync() {
      if (!navigator.onLine || document.hidden || active) return
      const c = new AbortController()
      active = c
      readTickets(direction, c.signal)
        .then((rows) => {
          if (c.signal.aborted) return
          update((old) => mergeList(old, direction, rows))
          setSyncError(false)
        })
        .catch(() => {
          if (!c.signal.aborted) setSyncError(true)
        })
        .finally(() => {
          active = undefined
        })
    }
    const timer = window.setInterval(sync, 30000)
    window.addEventListener('online', sync)
    document.addEventListener('visibilitychange', sync)
    return () => {
      active?.abort()
      window.clearInterval(timer)
      window.removeEventListener('online', sync)
      document.removeEventListener('visibilitychange', sync)
    }
  }, [user, busy, revision])
  useLayoutEffect(() => {
    if (!user) document.title = 'Вход · ISFeedBank'
    window.scrollTo(0, 0)
  }, [user])
  function enter(s: Session) {
    chooseRole(null)
    if (
      user?.role === s.role &&
      (s.role === 'admin' || s.role === 'cx_analyst' || user.direction === s.direction)
    )
      return
    if (user && (!allowLeave() || !discardComments())) return
    actAs('')
    drafts.current.clear()
    location.hash = s.role === 'cx_analyst' ? 'overview' : s.role === 'admin' ? 'routes' : 'desk'
    if (live) {
      wait(true)
      fail('')
      update([])
      setRoutes([])
    }
    rememberProfile(s)
    login(s)
  }
  if (!user) return <SignIn enter={enter} />
  const switcher = switchFrom && (
    <DemoProfile
      initiallyOpen
      scenario={{ ...switchFrom, denied: false }}
      onDismiss={() => chooseRole(null)}
      onChange={({ role, direction }) => enter({ role, direction })}
    />
  )
  if (user.role === 'cx_analyst')
    return (
      <>
        {switcher}
        <Analyst
          initial={initial}
          logout={logout}
          tickets={tickets}
          add={(rows) => {
            remember({ entries: rows, names: topicNames })
            update((old) => register(old, rows, routes))
          }}
        />
      </>
    )
  const { role, direction } = user
  const assigned = [...new Set(tickets.flatMap((t) => (t.owner_id ? [t.owner_id] : [])))]
  const owner = routes.find((r) => r.direction === direction)?.owner_id ?? ''
  const activeOwner = live ? signedOwner : owner
  const ownerChoices = [...new Set([owner, activeOwner, ...assigned].filter(Boolean))]
  const sections: Record<string, string> = role === 'admin' ? adminPages : casePages
  const [path, query] = hashValue.slice(1).split('?')
  const page = Object.hasOwn(sections, path) ? path : Object.keys(sections)[0]
  const params = new URLSearchParams(page === path ? query : undefined)
  const detail = role !== 'admin' && params.get('id')
  return (
    <>
      {switcher}
      <Header
        direction={role === 'admin' ? undefined : direction}
        role={role}
        current={page}
        refresh={() => {
          if (allowLeave()) refresh((r) => r + 1)
        }}
        busy={busy}
        logout={logout}
      />
      <DeskPage
        page={page + (detail || (role !== 'admin' ? ':' + (params.get('p') ?? 1) : ''))}
        title={detail ? 'Карточка обращения' : sections[page]}
      >
        {busy ? (
          <p role="status" className="notice">
            Загрузка…
          </p>
        ) : error ? (
          <p role="alert" className="notice">
            {error} <button onClick={() => refresh((r) => r + 1)}>Повторить</button>
          </p>
        ) : role === 'admin' ? (
          page === 'routes' ? (
            <RouteOverview routes={routes} />
          ) : (
            <Settings
              key={params.get('topic')}
              initialTopic={params.get('topic')}
              lock={lock}
              markDirty={markDirty}
              onReload={() => {
                markDirty(null)
                refresh((n) => n + 1)
              }}
              routes={routes}
              onUpdate={(next) =>
                setRoutes((prev) => prev.map((r) => (r.topic_id === next.topic_id ? next : r)))
              }
            />
          )
        ) : (
          <>
            {live && role === 'product_owner' && ownerChoices.length > 1 && (
              <label className="field">
                Учебный профиль владельца
                <select
                  disabled={hasPending}
                  value={activeOwner}
                  onChange={(e) => {
                    if (!discardComments()) return
                    drafts.current.clear()
                    actAs(e.target.value)
                  }}
                >
                  {ownerChoices.map((x) => (
                    <option key={x} value={x}>
                      {x}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {syncError && (
              <p className="notice" role="status">
                Не удалось обновить список. Показываем сохранённые данные.
              </p>
            )}
            <Cases
              markPending={markPending}
              key={actingOwner}
              drafts={drafts.current}
              page={page}
              params={params}
              items={tickets}
              profile={{ role, direction, owner: activeOwner }}
              routes={routes}
              update={update}
            />
          </>
        )}
      </DeskPage>
    </>
  )
}
createRoot(document.getElementById('root')!).render(<App />)
import './motion.css'
