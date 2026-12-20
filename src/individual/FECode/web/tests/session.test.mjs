import test from 'node:test'
import assert from 'node:assert/strict'
import { sessionFetch, startSession } from '../mobile/session.ts'

const scope = { role: 'head_of_direction', direction: 'cards' }
const grant = (access_token) =>
  Response.json({ access_token, owner: 'demo-cards', token_type: 'Bearer' })

test('Parallel reads share a grant and renew an expired demo session once', async (t) => {
  let sessions = 0
  const revoked = []
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    if (options.method === 'POST') {
      assert.deepEqual(JSON.parse(options.body), scope)
      return grant('test-' + ++sessions)
    }
    if (options.method === 'DELETE') {
      revoked.push(options.headers.Authorization)
      return new Response(null, { status: 204 })
    }
    const header = options.headers.get('Authorization')
    assert.ok(['Bearer test-1', 'Bearer test-2'].includes(header))
    return new Response(null, { status: header === 'Bearer test-1' ? 401 : 200 })
  })
  const leave = startSession('/api/v1', scope)
  const responses = await Promise.all([
    sessionFetch('/api/v1/cases'),
    sessionFetch('/api/v1/routing/topics'),
  ])
  assert.deepEqual(
    responses.map((r) => r.status),
    [200, 200],
  )
  assert.equal(sessions, 2)
  leave()
  await assert.rejects(sessionFetch('/api/v1/cases'), /Войдите/)
  assert.deepEqual(revoked, ['Bearer test-2'])
})

test('A pending login cannot send a request after switching roles', async (t) => {
  const delayed = Promise.withResolvers()
  let reads = 0
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    if (options.method === 'POST') return delayed.promise
    if (options.method !== 'DELETE') reads++
    return new Response(null, { status: 204 })
  })
  const leave = startSession('/api/v1', scope)
  const pending = sessionFetch('/api/v1/cases')
  leave()
  const logout = startSession('/api/v1', { ...scope, role: 'admin' })
  delayed.resolve(grant('old'))
  await assert.rejects(pending, /Сессия изменена/)
  assert.equal(reads, 0)
  logout()
})

test('A network failure does not resubmit a status change', async (t) => {
  let writes = 0
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    if (options.method === 'POST') return grant('active')
    if (options.method === 'PATCH') {
      writes++
      throw new Error('offline')
    }
    return new Response(null, { status: 204 })
  })
  const leave = startSession('/api/v1', { ...scope, role: 'product_owner' })
  await assert.rejects(sessionFetch('/api/v1/cases/example/status', { method: 'PATCH' }), /offline/)
  assert.equal(writes, 1)
  leave()
})

test('Renewal keeps the original employee when the default route changes', async (t) => {
  const profiles = []
  const identities = []
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    if (options.method === 'POST') {
      profiles.push(JSON.parse(options.body))
      return grant(String(profiles.length))
    }
    if (options.method === 'DELETE') return new Response(null, { status: 204 })
    return new Response(null, { status: profiles.length === 1 ? 401 : 200 })
  })
  const leave = startSession('/api/v1', { ...scope, role: 'product_owner' }, (id) => identities.push(id))
  assert.equal((await sessionFetch('/api/v1/cases')).status, 200)
  assert.equal(profiles[0].owner, undefined)
  assert.equal(profiles[1].owner, 'demo-cards')
  assert.deepEqual(identities, ['demo-cards', 'demo-cards'])
  leave()
})

test('Abort stops one caller while the shared profile request continues', async (t) => {
  const delayed = Promise.withResolvers()
  t.mock.method(globalThis, 'fetch', async (url, options) =>
    options.method === 'POST' ? delayed.promise : new Response(null, { status: 204 }),
  )
  const leave = startSession('/api/v1', scope)
  const controller = new AbortController()
  const cancelled = sessionFetch('/api/v1/cases', { signal: controller.signal })
  const other = sessionFetch('/api/v1/routing/topics')
  controller.abort()
  await assert.rejects(cancelled, /отменён/)
  delayed.resolve(grant('ok'))
  assert.equal((await other).status, 204)
  leave()
})
