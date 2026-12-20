// Shared by the web panel and the React Native client. All sample records are fictional.
export const directions = {
  cards: 'Карты',
  branches: 'Обслуживание в отделениях',
  mobile_app: 'Мобильное приложение',
  mortgage: 'Ипотека',
}
export type Direction = keyof typeof directions
export const directionIds = Object.keys(directions) as Direction[]
export const demoTopic: Record<Direction, string> = {
  cards: '102',
  branches: '109',
  mobile_app: '108',
  mortgage: '105',
}
export const statuses = {
  new: 'Новое',
  escalated: 'Эскалировано',
  in_progress: 'В работе',
  on_review: 'На проверке',
  rejected: 'Отклонено',
  closed: 'Закрыто',
}
export type State = keyof typeof statuses
export const stateIds = Object.keys(statuses) as State[]
export const actions: Record<State, string> = {
  new: 'Создать',
  in_progress: 'Взять в работу',
  on_review: 'На проверку',
  closed: 'Закрыть обращение',
  rejected: 'Отклонить',
  escalated: 'Эскалировать',
}
// Only the demo implements a transition policy. The API remains authoritative.
export const nextStates: Record<State, State[]> = {
  new: ['in_progress'],
  escalated: ['in_progress'],
  in_progress: ['on_review', 'closed', 'rejected'],
  on_review: ['closed', 'in_progress', 'rejected'],
  closed: [],
  rejected: [],
}
export type EventRecord = {
  at: string
  to_status: State
  from_status?: State | null
  author_id: string
  reason?: string | null
}
export type Ticket = {
  case_id: string
  direction: Direction
  topic_id: string
  owner_id: string | null
  target_owner_id?: string
  status: State
  created_at: string
  due_at: string | null
  first_reaction_at: string | null
  closed_at: string | null
  escalated_at: string | null
  escalated?: boolean
  version: number
  preview?: string
  review_text?: string
  history?: EventRecord[]
  recent_events?: Pick<EventRecord, 'at' | 'to_status'>[]
}
export function hasDetail(row: Ticket) {
  return !!row.review_text?.trim() && Array.isArray(row.history)
}

// A late read must never undo a confirmed transition or discard detail at the same version.
export function mergeDetail(items: Ticket[], incoming: Ticket) {
  return items.map((row) =>
    row.case_id === incoming.case_id &&
    row.direction === incoming.direction &&
    row.version <= incoming.version
      ? row.preview && !incoming.preview
        ? { ...incoming, preview: row.preview }
        : incoming
      : row,
  )
}

export function mergeList(items: Ticket[], direction: Direction, rows: Ticket[]) {
  const cached = new Map(items.map((row) => [row.case_id, row]))
  return [
    ...items.filter((row) => row.direction !== direction),
    ...rows.map((row) => {
      const old = cached.get(row.case_id)
      return old &&
        old.direction === direction &&
        (old.version > row.version || (old.version === row.version && hasDetail(old)))
        ? old
        : row
    }),
  ]
}

export type Role = 'product_owner' | 'head_of_direction'
export type Profile = { role: Role; direction: Direction; owner: string }
export type Command = { caseId: string; to_status: State; expected_version: number; reason?: string }
export const escalated = (c: Ticket) => !!(c.escalated_at || c.escalated || c.status === 'escalated')
export const overdue = (c: Ticket, now = Date.now()) =>
  !c.first_reaction_at && !!c.due_at && Date.parse(c.due_at) < now
export const stamp = (date?: string | null) =>
  date
    ? new Date(date).toLocaleString('ru-RU', {
        day: 'numeric',
        month: 'short',
        hour: '2-digit',
        minute: '2-digit',
        timeZone: 'UTC',
      }) + ' UTC'
    : 'Не задано'
export function reaction(c: Ticket) {
  if (c.first_reaction_at) return 'Взято в работу · ' + stamp(c.first_reaction_at)
  if (!c.due_at) return 'Срок пока не назначен'
  return (overdue(c) ? 'Просрочено · ' : 'Ответить до ') + stamp(c.due_at)
}
export function canWrite(c: Ticket, p: Profile) {
  return c.direction === p.direction && p.role === 'product_owner' && !!p.owner && c.owner_id === p.owner
}
export function filterTickets(
  items: Ticket[],
  p: Profile,
  status: State | '',
  flag: 'all' | 'yes' | 'no',
) {
  return items.filter(
    (c) =>
      c.direction === p.direction &&
      (!status || c.status === status) &&
      (flag === 'all' || escalated(c) === (flag === 'yes')),
  )
}
export const sampleText = {
  cards: [
    'Карту не доставили в назначенный день.',
    'Списали комиссию за обслуживание карты дважды.',
    'После перевыпуска не получается активировать карту.',
    'Обещали перевыпустить карту за неделю, но она ещё не готова.',
  ],
  branches: [
    'В отделении ждал больше часа.',
    'В офисе не приняли заявление.',
    'В отделении не работает электронная очередь.',
    'В офисе не выдали справку в срок.',
  ],
  mobile_app: [
    'Не могу войти в приложение после обновления.',
    'В приложении пропали выписки.',
    'Приложение закрывается при оплате.',
    'В приложении не видно счёт.',
  ],
  mortgage: [
    'Ипотечную заявку рассматривают уже две недели.',
    'Не пересчитали платёж по ипотеке.',
    'Нет графика платежей по ипотеке.',
    'Не выдали справку по ипотеке.',
  ],
}
export function exampleTickets(now = Date.now()): Ticket[] {
  const time = (h: number) => new Date(now - h * 3600000).toISOString()
  return directionIds.flatMap((direction, i) =>
    sampleText[direction].map((review_text, j) => {
      const status: State = (['new', 'escalated', 'in_progress', 'on_review'] as const)[j]
      const created_at = time([4, 32, 49, 18][j]),
        due_at = time([4, 32, 49, 18][j] - 24)
      const owner_id = 'demo-' + direction
      const history: EventRecord[] = [{ at: created_at, to_status: 'new', author_id: 'Система' }]
      const escalated_at = j === 1 || j === 2 ? due_at : null
      if (escalated_at) history.push({ at: due_at, to_status: 'escalated', author_id: 'Система' })
      const first_reaction_at = j > 1 ? time(j === 2 ? 19 : 15) : null
      if (first_reaction_at)
        history.push({ at: first_reaction_at, to_status: 'in_progress', author_id: owner_id })
      if (j === 3) history.push({ at: time(6), to_status: status, author_id: owner_id })
      return {
        case_id: String(1804 + i * 10 - j),
        direction,
        topic_id: demoTopic[direction],
        owner_id,
        review_text,
        created_at,
        due_at,
        first_reaction_at,
        closed_at: null,
        escalated_at,
        status,
        version: history.length,
        history,
      }
    }),
  )
}
export function makeCommand(c: Ticket, next: State, reason: string): Command {
  return {
    caseId: c.case_id,
    to_status: next,
    expected_version: c.version,
    reason: reason.trim() || undefined,
  }
}
export function applyDemo(items: Ticket[], p: Profile, cmd: Command, now = new Date().toISOString()) {
  const c = items.find((r) => r.case_id === cmd.caseId)
  if (!c || !canWrite(c, p)) return { items, code: 403 }
  if (c.version !== cmd.expected_version) return { items, code: 409 }
  const to = cmd.to_status
  if (!nextStates[c.status].includes(to) || (to === 'rejected' && !cmd.reason?.trim()))
    return { items, code: 422 }
  const updated: Ticket = {
    ...c,
    status: to,
    version: c.version + 1,
    first_reaction_at: c.first_reaction_at ?? (to === 'in_progress' ? now : null),
    closed_at: to === 'closed' ? now : null,
    history: [
      ...(c.history ?? []),
      { at: now, author_id: p.owner, from_status: c.status, to_status: to, reason: cmd.reason },
    ],
  }
  return { items: items.map((r) => (r === c ? updated : r)), code: 200 }
}
export function parallelUpdate(items: Ticket[], p: Profile, c: Ticket) {
  const to = nextStates[c.status][0]
  if (!to) return items
  const result = applyDemo(items, p, makeCommand(c, to, 'Изменено в другой сессии'))
  return result.items.map((x) =>
    x.case_id === c.case_id && result.code === 200
      ? {
          ...x,
          history: x.history?.map((e, i, a) =>
            i === a.length - 1 ? { ...e, author_id: p.owner + ' · другая сессия' } : e,
          ),
        }
      : x,
  )
}
export const resultMessage = (code: number) =>
  code === 409
    ? 'Конфликт версий. Изменение не применено. Показана актуальная карточка.'
    : code === 403
      ? 'Нет права изменить это обращение.'
      : code === 422
        ? 'Проверьте переход и причину изменения.'
        : code === 200
          ? 'Статус изменён в демо.'
          : 'Смена статуса недоступна.'
export type Route = {
  topic_id: string
  name: string
  direction: Direction | null
  allowed_direction: Direction | null
  auto_create_case: boolean
  reaction_hours: number
  owner_id: string | null
}
export function validateRoute(r: Route) {
  return routeIssue(r)?.message ?? ''
}
export function routeIssue(
  r: Route,
): { field: 'owner_id' | 'reaction_hours' | 'direction'; message: string } | undefined {
  if (!r.owner_id?.trim() || /\s/.test(r.owner_id))
    return { field: 'owner_id', message: 'Укажите ID владельца без пробелов.' }
  if (!Number.isSafeInteger(r.reaction_hours) || r.reaction_hours <= 0)
    return {
      field: 'reaction_hours',
      message: 'Срок первой реакции должен быть целым числом больше нуля.',
    }
  if (Date.now() + r.reaction_hours * 3600000 > Date.UTC(9999, 11, 31, 23, 59, 59))
    return { field: 'reaction_hours', message: 'Срок выходит за пределы допустимой даты.' }
  if (!r.direction || r.allowed_direction !== r.direction)
    return { field: 'direction', message: 'Направление не соответствует теме.' }
}

export const shortId = (id: string) => (id.length > 14 ? id.slice(0, 8) + '…' : id)
