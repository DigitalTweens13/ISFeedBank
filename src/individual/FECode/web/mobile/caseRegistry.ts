import { canWrite, escalated, overdue, statuses, type Profile, type Ticket } from './flow.ts'
import { ownerLabel } from './control.ts'
import { isWaiting } from './owner.ts'

export const caseFields = {
  status: 'Статус',
  focus: 'Первая реакция',
  flag: 'Эскалация',
  mine: 'Назначение',
} as const
export type CaseField = keyof typeof caseFields
export const fieldKeys = Object.keys(caseFields) as CaseField[]
export const caseLabels: Record<CaseField, Record<string, string>> = {
  status: { ...statuses, active: 'В работе и на проверке' },
  focus: { waiting: 'Ждут реакции', late: 'Просрочены', answered: 'Есть реакция' },
  flag: { yes: 'Была эскалация', no: 'Без эскалации' },
  mine: { yes: 'Назначены мне', other: 'Другие владельцы', none: 'Без владельца' },
}
export type CaseSelection = Partial<Record<CaseField, string>>
export function readSelection(params: URLSearchParams, owner: boolean, raised: boolean) {
  const values: CaseSelection = {}
  for (const key of fieldKeys) {
    if ((key === 'mine' && !owner) || (key === 'flag' && raised)) continue
    const value = params.get(key)
    if (value && Object.hasOwn(caseLabels[key], value)) values[key] = value
  }
  return values
}

// Each facet is restricted by every other selection. Its own alternatives
// remain available, so changing a value doesn't require clearing it first.
export function caseRegistry(
  items: Ticket[],
  profile: Profile,
  selection: CaseSelection,
  term: string,
  raised: boolean,
  now: number,
) {
  const options = {
    status: new Set<string>(),
    mine: new Set<string>(),
    flag: new Set<string>(),
    focus: new Set<string>(),
  }
  const query = term.toLocaleLowerCase('ru').trim()
  const prefix = query
    .replace(/^№\s*/, '')
    .replace(/(?:…|\.{3})$/, '')
    .trim()
  const list: Ticket[] = []
  // The assignment control depends on the entire direction, even during a search.
  const owners = new Set<string>()
  let allMine = true
  for (const c of items) {
    if (c.direction !== profile.direction) continue
    if (profile.role === 'product_owner') {
      if (c.owner_id && owners.size < 2) owners.add(c.owner_id)
      if (!canWrite(c, profile)) allMine = false
    }
    const wasRaised = escalated(c)
    if (raised && !wasRaised) continue
    if (
      query &&
      !(prefix && c.case_id.toLocaleLowerCase('ru').startsWith(prefix)) &&
      ![c.preview, c.owner_id, ownerLabel(c.owner_id, c.direction)].some((value) =>
        value?.toLocaleLowerCase('ru').includes(query),
      )
    )
      continue
    const mine = !c.owner_id ? 'none' : canWrite(c, profile) ? 'yes' : 'other'
    const flag = wasRaised ? 'yes' : 'no'
    const waiting = isWaiting(c)
    const late = waiting && overdue(c, now)
    const statusOK =
      selection.status === 'active'
        ? c.status === 'in_progress' || c.status === 'on_review'
        : !selection.status || selection.status === c.status
    const mineOK = !selection.mine || selection.mine === mine
    const flagOK = !selection.flag || selection.flag === flag
    const focusOK =
      !selection.focus ||
      (selection.focus === 'late'
        ? late
        : selection.focus === 'waiting'
          ? waiting
          : !!c.first_reaction_at)
    if (mineOK && flagOK && focusOK) options.status.add(c.status)
    if (statusOK && flagOK && focusOK && profile.role === 'product_owner') options.mine.add(mine)
    if (statusOK && mineOK && focusOK && !raised) options.flag.add(flag)
    if (statusOK && mineOK && flagOK) {
      if (waiting) options.focus.add('waiting')
      if (late) options.focus.add('late')
      if (c.first_reaction_at) options.focus.add('answered')
      if (focusOK) list.push(c)
    }
  }
  // Overview links carry mine=yes. Omit only a redundant chip, keeping the scope
  // intact if a refresh brings in tickets belonging to someone else.
  const applied = { ...selection }
  if (allMine && applied.mine === 'yes') delete applied.mine
  return { list, options, applied, multipleOwners: owners.size > 1 }
}
