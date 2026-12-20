import type { Direction, Role } from './flow.ts'

type Scope = { role: Role | 'admin' | 'cx_analyst'; direction: Direction; owner?: string }
type Session = {
  url: string
  profile: Scope
  onOwner?: (owner: string) => void
  grant?: Promise<string>
}

// One client per tab or native runtime. Keep tokens out of URLs and storage.
let active: Session | undefined

export function startSession(base: string, profile: Scope, onOwner?: (owner: string) => void) {
  const session: Session = { url: base + '/demo/session', profile: { ...profile }, onOwner }
  active = session
  return () => {
    if (active === session) active = undefined
    void session.grant
      ?.then((token) =>
        fetch(session.url, {
          method: 'DELETE',
          headers: { Authorization: 'Bearer ' + token },
        }),
      )
      .catch(() => {}) // Offline sessions expire on the server.
  }
}

async function issue(session: Session) {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), 10000)
  try {
    return await requestGrant(session, controller.signal)
  } finally {
    clearTimeout(timer)
  }
}

async function requestGrant(session: Session, signal: AbortSignal) {
  const { url, profile } = session
  const { role, direction, owner } = profile
  const response = await fetch(url, {
    method: 'POST',
    signal,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      role,
      direction: role === 'admin' || role === 'cx_analyst' ? undefined : direction,
      owner: role === 'product_owner' && owner ? owner : undefined,
    }),
  })
  if (!response.ok) throw Error('Не удалось открыть сессию. Проверьте выбранный профиль.')
  const grant = await response.json()
  if (!grant.access_token || grant.token_type !== 'Bearer')
    throw Error('Не удалось подтвердить профиль.')
  if (role === 'product_owner') {
    // W08 changes future assignments. A renewal must preserve the signed-in employee.
    if (!grant.owner || (owner && grant.owner !== owner)) throw Error('Проверьте профиль владельца.')
    profile.owner = grant.owner
    if (active === session) session.onOwner?.(grant.owner)
  }
  return grant.access_token as string
}

// Cancelling one caller must not cancel a grant shared by other readers.
function waitForGrant(grant: Promise<string>, signal?: AbortSignal | null) {
  if (!signal) return grant
  return new Promise<string>((resolve, reject) => {
    const cancel = () => reject(new Error('Запрос отменён.'))
    if (signal.aborted) return cancel()
    signal.addEventListener('abort', cancel, { once: true })
    grant.then(resolve, reject).finally(() => signal.removeEventListener('abort', cancel))
  })
}
export async function sessionFetch(url: string, options: RequestInit = {}) {
  if (options.signal?.aborted) throw Error('Запрос отменён.')
  const session = active
  if (!session) throw Error('Войдите в систему.')
  // Renew only an explicitly refused session. A lost PATCH response is never retried here.
  for (let attempt = 0; ; attempt++) {
    const grant = (session.grant ??= issue(session).catch((error) => {
      session.grant = undefined
      throw error
    }))
    const token = await waitForGrant(grant, options.signal)
    if (active !== session || options.signal?.aborted) throw Error('Сессия изменена.')
    const headers = new Headers(options.headers)
    headers.set('Authorization', 'Bearer ' + token)
    const result = await fetch(url, { ...options, headers })
    if (result.status !== 401 || attempt !== 0 || session !== active) return result
    if (session.grant === grant) session.grant = undefined
  }
}
