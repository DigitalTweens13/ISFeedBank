import { saveStatus, type Queued, uncertainMessage, RejectedChange } from '../mobile/backend.ts'
import { shortId, mergeDetail, hasDetail } from '../mobile/flow.ts'
import { useEffect, useState, useRef, useMemo, type Dispatch, type SetStateAction } from 'react'
import {
  type Ticket,
  type Profile,
  type Route,
  type Command,
  parallelUpdate,
  canWrite,
  applyDemo,
  resultMessage,
  makeCommand,
  nextStates,
  actions,
  directions,
  stamp,
  escalated,
  overdue,
  statuses,
} from '../mobile/flow.ts'
import { ownerLabel, eventReason } from '../mobile/control.ts'
import { isWaiting, ownerQueue, orderOptions, type Order } from '../mobile/owner.ts'
import { OwnerDeadline, OwnerReview } from './OwnerCase.tsx'
import { caseRegistry, readSelection } from '../mobile/caseRegistry.ts'
import { CaseToolbar } from './CaseToolbar.tsx'
import { Overview, replaceHash } from './Workspace.tsx'
import { Icon } from './ui.tsx'
import { live } from './source.ts'
import { readDetail } from './desk.ts'
function Badge({ c }: { c: Ticket }) {
  return <span className={'badge ' + c.status}>{statuses[c.status]}</span>
}
// A command belongs to one signed-in profile. The server alone confirms transitions.
function useSessionCommands(
  items: Ticket[],
  profile: Profile,
  update: Dispatch<SetStateAction<Ticket[]>>,
  drafts: Map<string, string>,
) {
  const [pending, setPending] = useState<Record<string, Queued>>({})
  const [notices, notify] = useState<Record<string, string>>({})
  const [lost, network] = useState(!navigator.onLine)
  const [simulated, simulate] = useState(false)
  const offline = lost || simulated
  // The promise can settle before React commits the pending-state update.
  // Never start the same queued object twice, even on an intervening render.
  const sending = useRef<Queued | null>(null)
  const [conflict, change] = useState('')
  useEffect(() => {
    function refresh() {
      network(!navigator.onLine)
    }
    window.addEventListener('online', refresh)
    window.addEventListener('offline', refresh)
    return () => {
      window.removeEventListener('online', refresh)
      window.removeEventListener('offline', refresh)
    }
  }, [])
  useEffect(() => {
    const cmd = Object.values(pending).find((q) => q.delivery !== 'uncertain')
    if (!cmd || offline || (sending.current && Object.values(pending).includes(sending.current))) return
    sending.current = cmd
    const id = cmd.caseId
    async function send(cmd: Queued) {
      let message = ''
      let saved = false
      let uncertain = false
      try {
        if (live) {
          const result = await saveStatus(cmd)
          saved = result.saved
          message = result.message
          update((old) => mergeDetail(old, result.row))
        } else {
          const target = items.find((x) => x.case_id === id)
          const result = applyDemo(
            conflict === id && target ? parallelUpdate(items, profile, target) : items,
            profile,
            cmd,
          )
          saved = result.code === 200
          message = resultMessage(result.code)
          update(result.items)
        }
        if (saved) drafts.delete(id)
      } catch (e) {
        uncertain = live && !(e instanceof RejectedChange)
        message = uncertain ? uncertainMessage : (e as Error).message
      } finally {
        notify((prev) => ({ ...prev, [id]: message }))
        change('')
        setPending((prev) => {
          const next = { ...prev }
          if (uncertain) next[id] = { ...cmd, delivery: 'uncertain' }
          else delete next[id]
          return next
        })
      }
    }
    void send(cmd)
  }, [pending, offline, items, profile, conflict, drafts, update])
  function enqueue(cmd: Command) {
    notify((old) => ({ ...old, [cmd.caseId]: '' }))
    setPending((old) => ({ ...old, [cmd.caseId]: { ...cmd, actor: profile } }))
  }
  function resolve(id: string, retry: boolean) {
    setPending((old) => {
      if (old[id]?.delivery !== 'uncertain') return old
      const next = { ...old }
      if (retry) next[id] = { ...old[id], delivery: 'retry' }
      else delete next[id]
      return next
    })
    notify((old) => ({ ...old, [id]: retry ? '' : 'Повтор отменён. Проверьте историю обращения.' }))
  }
  return { pending, notices, offline, lost, simulate, enqueue, conflict, change, resolve }
}
function Detail({
  drafts,
  now,
  source,
  profile,
  topic,
  session,
  update,
}: {
  update: Dispatch<SetStateAction<Ticket[]>>
  drafts: Map<string, string>
  source: Ticket
  now: number
  profile: Profile
  topic: string
  session: ReturnType<typeof useSessionCommands>
}) {
  const { offline, lost, simulate, change } = session
  const pending = session.pending[source.case_id]
  const notice = session.notices[source.case_id]
  const external = session.conflict === source.case_id
  const [failed, fail] = useState(false)
  const [reason, write] = useState(() => drafts.get(source.case_id) ?? '')
  useEffect(() => {
    if (!pending && !drafts.has(source.case_id)) write('')
  }, [pending, drafts, source.case_id])
  useEffect(() => {
    if (!live || offline) return
    fail(false)
    const c = new AbortController()
    readDetail(source.case_id, c.signal)
      .then((result) => {
        if (
          !hasDetail(result) ||
          result.direction !== profile.direction ||
          result.case_id !== source.case_id
        )
          throw Error('Карточка недоступна')
        if (!c.signal.aborted) update((old) => mergeDetail(old, result))
      })
      .catch(() => {
        if (!c.signal.aborted) fail(true)
      })
    return () => c.abort()
  }, [source.case_id, source.version, profile.direction, offline, update])
  const c = !live || hasDetail(source) ? source : undefined
  if ((failed || !c) && pending?.delivery === 'uncertain')
    return (
      <section className="steps">
        <p role="alert">Карточка недоступна. {uncertainMessage}</p>
        <button
          className="primary"
          disabled={offline}
          onClick={() => session.resolve(source.case_id, true)}
        >
          Проверить и повторить
        </button>
        <button className="link" onClick={() => session.resolve(source.case_id, false)}>
          Отменить повтор
        </button>
      </section>
    )
  if (failed && !offline) return <p role="alert">Карточка недоступна. Обновите список обращений.</p>
  if (!c)
    return (
      <p role="status">
        {offline ? 'Без связи можно открыть только сохранённые карточки.' : 'Открываем обращение…'}
      </p>
    )
  const writable = canWrite(c, profile)
  const owner = profile.role === 'product_owner'
  return (
    <div className="page">
      <div className="row heading">
        <h1>Обращение № {shortId(c.case_id)}</h1>
        <Badge c={c} />
      </div>
      <div className="twocol caseDetail">
        <div>
          <section className="caseSubject">
            <div className="caseQuote">
              <span className="eyeline">{topic}</span>
              <h2>Отзыв клиента</h2>
              <OwnerReview ticket={c} />
            </div>
            <dl>
              {shortId(c.case_id) !== c.case_id && (
                <div>
                  <dt>ID обращения</dt>
                  <dd>{c.case_id}</dd>
                </div>
              )}
              {[
                ['Направление', directions[c.direction]],
                ['Владелец', ownerLabel(c.owner_id, c.direction)],
                ['Создано', stamp(c.created_at)],
                ['Срок первой реакции', stamp(c.due_at)],
                [
                  'Первая реакция',
                  c.first_reaction_at
                    ? stamp(c.first_reaction_at)
                    : overdue(c, now)
                      ? 'Просрочена'
                      : 'Ожидается',
                ],
                [
                  'Эскалация',
                  escalated(c) ? (c.escalated_at ? stamp(c.escalated_at) : 'Была') : 'Не было',
                ],
              ].map(([label, value]) => (
                <div key={label}>
                  <dt>{label}</dt>
                  <dd>{value}</dd>
                </div>
              ))}
            </dl>
          </section>
        </div>
        <section className="caseHistory">
          <h2>История обращения</h2>
          {c.history?.length ? (
            <ol className="history">
              {c.history.map((e, i) => (
                <li key={i}>
                  <strong>
                    {e.from_status === e.to_status && e.to_status === 'new'
                      ? 'Назначение'
                      : statuses[e.to_status]}
                  </strong>
                  <small>
                    {stamp(e.at)} · {ownerLabel(e.author_id, c.direction)}
                  </small>
                  {e.reason && <p>{eventReason(e, c.direction)}</p>}
                </li>
              ))}
            </ol>
          ) : (
            <p className="note">API не передал историю изменений.</p>
          )}
        </section>
        <section className="work">
          <h2>{profile.role === 'head_of_direction' ? 'Контроль реакции' : 'Работа с обращением'}</h2>
          <div className="ownerTiming">
            <Icon id={c.first_reaction_at ? 'check' : 'clock'} />
            <OwnerDeadline ticket={c} now={now} detail monitor={!owner} />
          </div>
          {notice && (
            <p role="status" className="info">
              {notice}
            </p>
          )}
          {!owner ? null : !writable ? (
            <p className="info">Обращение назначено другому владельцу.</p>
          ) : (
            <>
              {pending?.delivery === 'uncertain' ? (
                <div className="steps">
                  <strong>Действие · {statuses[pending.to_status]}</strong>
                  {pending.reason && <p>{pending.reason}</p>}
                  <button
                    className="primary"
                    disabled={offline}
                    onClick={() => session.resolve(c.case_id, true)}
                  >
                    Проверить и повторить
                  </button>
                  <button className="link" onClick={() => session.resolve(c.case_id, false)}>
                    Отменить повтор
                  </button>
                </div>
              ) : pending ? (
                <div className="info">
                  <strong>В очереди · {statuses[pending.to_status]}</strong>
                  <p>
                    До отправки статус не изменится. Можно вернуться к списку. До подтверждения оставьте
                    вкладку открытой.
                  </p>
                  {!live && (
                    <button className="link" disabled={external} onClick={() => change(c.case_id)}>
                      {external
                        ? 'Другое устройство отправило изменение'
                        : 'Демо · изменить с другого устройства'}
                    </button>
                  )}
                </div>
              ) : nextStates[c.status].length ? (
                <div className="steps">
                  <label className="field">
                    {isWaiting(c) ? 'Комментарий (необязательно)' : 'Комментарий к решению'}
                    <textarea
                      maxLength={2000}
                      value={reason}
                      onChange={(e) => {
                        const value = e.target.value
                        if (value) drafts.set(source.case_id, value)
                        else drafts.delete(source.case_id)
                        write(value)
                      }}
                      placeholder={isWaiting(c) ? 'Что нужно проверить?' : 'Что удалось выяснить?'}
                      rows={3}
                    />
                  </label>
                  {nextStates[c.status].includes('rejected') && (
                    <small>Причина обязательна для отклонения.</small>
                  )}
                  {nextStates[c.status].map((s, i) => (
                    <button
                      key={s}
                      disabled={s === 'rejected' && !reason.trim()}
                      className={
                        s === 'rejected' ? 'secondary rejectAction' : i ? 'secondary' : 'primary'
                      }
                      onClick={() => session.enqueue(makeCommand(c, s, reason))}
                    >
                      {s === 'in_progress' && c.status === 'on_review' ? 'Вернуть в работу' : actions[s]}
                    </button>
                  ))}
                </div>
              ) : (
                <>
                  <p className="info">Работа с обращением завершена.</p>
                  {reason && (
                    <label className="field">
                      Неотправленная причина
                      <textarea readOnly rows={3} value={reason} />
                    </label>
                  )}
                </>
              )}
              {!lost && !live && (pending || nextStates[c.status].length > 0) && (
                <button
                  className="link network"
                  onClick={() => {
                    simulate(!offline)
                  }}
                >
                  {offline ? 'Восстановить связь' : 'Демо · отключить связь'}
                </button>
              )}
            </>
          )}
        </section>
      </div>
    </div>
  )
}
export function Cases({
  markPending,
  drafts,
  items,
  profile,
  routes,
  update,
  page,
  params,
}: {
  drafts: Map<string, string>
  items: Ticket[]
  profile: Profile
  routes: Route[]
  update: Dispatch<SetStateAction<Ticket[]>>
  markPending: (busy: boolean) => void
  page: string
  params: URLSearchParams
}) {
  const session = useSessionCommands(items, profile, update, drafts)
  useEffect(() => {
    const active = Object.keys(session.pending).length > 0
    markPending(active)
    if (!active) return
    function warn(e: BeforeUnloadEvent) {
      e.preventDefault()
      e.returnValue = true
    }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [markPending, session.pending])
  const owner = profile.role === 'product_owner'
  const mine = owner && (page === 'desk' || params.get('mine') === 'yes')
  const orderKey = params.get('order') ?? ''
  const order: Order =
    page !== 'desk' && Object.hasOwn(orderOptions, orderKey) ? (orderKey as Order) : 'urgent'
  const raised = page === 'escalations'
  const id = params.get('id')
  const selection = readSelection(params, owner, raised)
  function link(key: string, value: string) {
    const query = new URLSearchParams(params)
    if (key !== 'id' && key !== 'p') query.delete('p')
    if (!value || value === 'all') query.delete(key)
    else query.set(key, value)
    return '#' + page + (query.size ? '?' + query : '')
  }
  function change(key: string, value: string) {
    replaceHash(link(key, value))
  }
  const [term, search] = useState('')
  const [searchPage, setSearchPage] = useState(page)
  if (page !== searchPage) {
    setSearchPage(page)
    search('')
  }
  const { direction, role, owner: ownerId } = profile
  const sorted = useMemo(() => {
    const actor = { direction, role, owner: ownerId }
    return ownerQueue(items, actor, order)
  }, [items, direction, role, ownerId, order])
  const filtered = page === 'desk' && owner ? sorted.filter((c) => canWrite(c, profile)) : sorted
  const waiting = filtered.filter(isWaiting)
  const [tick, refreshClock] = useState(0)
  const now = Date.now()
  const nextDeadline = (id ? items.filter((c) => c.case_id === id && isWaiting(c)) : waiting).reduce(
    (next, c) => {
      const due = c.due_at ? Date.parse(c.due_at) : NaN
      return due >= now ? Math.min(next, due) : next
    },
    Infinity,
  )
  useEffect(() => {
    // A ticket is overdue strictly after its deadline. Cap delays to the browser timer range.
    const delay = Math.min(60000, Math.max(0, nextDeadline + 1 - Date.now()))
    const timer = window.setTimeout(() => refreshClock((n) => n + 1), delay)
    return () => window.clearTimeout(timer)
  }, [nextDeadline, tick])
  const {
    list: visible,
    options,
    applied,
    multipleOwners,
  } = caseRegistry(page === 'desk' || id ? [] : sorted, profile, selection, term, raised, now)
  const filteredByUser = !!term || Object.keys(applied).length > 0
  const size = 25
  const pages = Math.max(1, Math.ceil(visible.length / size))
  const current = Math.min(pages, Math.max(1, Math.trunc(Number(params.get('p'))) || 1))
  const rows = visible.slice((current - 1) * size, current * size)
  const selected = items.find((c) => c.case_id === id && c.direction === profile.direction)
  const topic = (c: Ticket) =>
    routes.find((t) => t.topic_id === c.topic_id)?.name ?? directions[c.direction]
  const warnings =
    !id &&
    Object.values(session.pending)
      .filter((q) => q.delivery === 'uncertain')
      .map((q) => (
        <p role="alert" key={q.caseId} className="notice">
          Отправка не подтверждена.{' '}
          <a className="link" href={link('id', q.caseId)}>
            Проверить обращение № {shortId(q.caseId)}
          </a>
        </p>
      ))
  if (page === 'desk' && !id)
    return (
      <>
        {warnings}
        <Overview items={filtered} profile={profile} now={now} />
      </>
    )
  return (
    <div className="caseRoot">
      {warnings}
      {id ? (
        <>
          <a href={link('id', '')} className="link back">
            <Icon id="back" />
            {page === 'desk' ? 'К обзору' : raised ? 'К эскалациям' : 'К обращениям'}
          </a>
          {selected ? (
            <Detail
              drafts={drafts}
              key={id}
              source={selected}
              now={now}
              topic={topic(selected)}
              session={session}
              update={update}
              profile={profile}
            />
          ) : (
            <p role="alert">Обращение недоступно для этого направления.</p>
          )}
        </>
      ) : (
        <>
          <div className="row title heading">
            <h1>{raised ? 'Эскалации' : 'Обращения'}</h1>
            <span className="eyeline">{directions[profile.direction]}</span>
          </div>
          <section className="registry" aria-label="Реестр обращений">
            <CaseToolbar
              key={page}
              selection={applied}
              multipleOwners={multipleOwners}
              options={options}
              count={visible.length}
              term={term}
              setTerm={(value) => {
                search(value)
                if (params.has('p')) change('p', '')
              }}
              order={order}
              raised={raised}
              change={change}
              reset={() => {
                search('')
                replaceHash('#' + page + (order === 'urgent' ? '' : '?order=' + order))
              }}
            />
            {!visible.length && (
              <div className="emptyCases">
                <Icon id={raised ? 'flag' : 'inbox'} />
                <strong>
                  {raised && !term && !selection.status
                    ? selection.focus === 'waiting'
                      ? 'Активных эскалаций нет'
                      : selection.focus === 'answered'
                        ? 'Эскалаций с первой реакцией пока нет'
                        : !filteredByUser
                          ? 'Эскалаций пока нет'
                          : 'По выбранным условиям обращений нет'
                    : 'По выбранным условиям обращений нет'}
                </strong>
                <a className="link" href="#cases" onClick={() => search('')}>
                  Все обращения <Icon id="arrow" />
                </a>
              </div>
            )}
            {visible.length > 0 && (
              <div className="caseLabels" aria-hidden="true">
                <span>{owner ? 'Обращение' : 'Обращение и владелец'}</span>
                <span>Статус</span>
                <span>{raised ? 'Эскалация и первая реакция' : 'Первая реакция'}</span>
              </div>
            )}
            {rows.map((c) => (
              <a key={c.case_id} className="caseRow" href={link('id', c.case_id)}>
                <span>
                  <strong className="casePreview">{c.preview || c.review_text || topic(c)}</strong>
                  <small>
                    № {shortId(c.case_id)} ·{' '}
                    {mine
                      ? stamp(c.created_at)
                      : owner && canWrite(c, profile)
                        ? 'Назначено мне'
                        : ownerLabel(c.owner_id, c.direction)}
                    {!mine && order !== 'urgent' && ' · ' + stamp(c.created_at)}
                  </small>
                </span>
                <span>
                  <Badge c={c} />
                  {session.pending[c.case_id] && (
                    <small>
                      {session.pending[c.case_id].delivery === 'uncertain'
                        ? 'Проверьте отправку'
                        : 'Ожидает отправки'}
                    </small>
                  )}
                  {!raised && escalated(c) && c.status !== 'escalated' && <small>Была эскалация</small>}
                </span>
                <span>
                  {raised && (
                    <small className="raisedAt">
                      {c.escalated_at
                        ? 'Эскалация · ' + stamp(c.escalated_at)
                        : 'Время эскалации неизвестно'}
                    </small>
                  )}
                  <OwnerDeadline ticket={c} now={now} />
                </span>
                <Icon id="right" />
              </a>
            ))}
            {pages > 1 && (
              <div className="tips casePager">
                {current > 1 && <a href={link('p', String(current - 1))}>Назад</a>}
                <label>
                  Страница{' '}
                  <select
                    aria-label="Страница обращений"
                    value={current}
                    onChange={(e) => change('p', e.target.value)}
                  >
                    {Array.from({ length: pages }, (_, i) => (
                      <option key={i} value={i + 1}>
                        {i + 1}
                      </option>
                    ))}
                  </select>{' '}
                  из {pages}
                </label>
                {current < pages && <a href={link('p', String(current + 1))}>Далее</a>}
              </div>
            )}
          </section>
        </>
      )}
    </div>
  )
}
