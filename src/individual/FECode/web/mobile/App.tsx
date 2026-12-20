import { startSession, sessionFetch } from './session'
import { Queue } from './Queue'
import { TicketDetail } from './TicketDetail'
import { s, ice, Button, Choice, Logo, Refresh, Sheet } from './Controls'
import { mergeDetail, mergeList, hasDetail } from './flow'
import {
  api,
  saveStatus,
  listCases,
  getCase,
  type Queued,
  RejectedChange,
  uncertainMessage,
} from './backend'
import React, { useLayoutEffect, useEffect, useState, useRef, useMemo } from 'react'
import { AppState, BackHandler, Pressable, Text, View, StatusBar } from 'react-native'
import NetInfo from '@react-native-community/netinfo'
import { SafeAreaProvider, SafeAreaView } from 'react-native-safe-area-context'
import {
  directions,
  directionIds,
  exampleTickets,
  parallelUpdate,
  canWrite,
  applyDemo,
  makeCommand,
  resultMessage,
  type Direction,
  type Role,
  type State,
} from './flow'

NetInfo.configure({ reachabilityShouldRun: () => false })
type InitialScope = { initialRole?: Role; initialDirection?: Direction }
export default function App(props: InitialScope) {
  return (
    <SafeAreaProvider>
      <SafeAreaView style={[s.screen, { backgroundColor: 'white' }]}>
        <StatusBar barStyle="dark-content" />
        <Workspace {...props} />
      </SafeAreaView>
    </SafeAreaProvider>
  )
}
function Workspace({ initialRole = 'product_owner', initialDirection = 'cards' }: InitialScope) {
  const [items, setItems] = useState(() => (api ? [] : exampleTickets()))
  const [revision, reload] = useState(0),
    [loading, wait] = useState(!!api),
    [error, fail] = useState('')
  const [role, setRole] = useState<Role>(initialRole),
    [direction, setDirection] = useState<Direction>(initialDirection)
  const [id, select] = useState('')
  const [settings, showSettings] = useState(false)
  const [topics, setTopics] = useState<Record<string, string>>({})
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 30000)
    return () => clearInterval(timer)
  }, [])
  const [drafts, setDrafts] = useState<Record<string, string>>({})
  const reason = drafts[id] ?? ''
  function setReason(value: string) {
    setDrafts((old) => ({ ...old, [id]: value }))
  }
  const [queue, setQueue] = useState<Queued[]>([]),
    [notices, setNotices] = useState<Record<string, string>>({})
  const [local, setLocal] = useState(false),
    [lost, setLost] = useState(false)
  const offline = local || lost
  const [loaded, setLoaded] = useState<Partial<Record<Direction, boolean>>>({})
  const [saving, save] = useState(false)
  const pendingChanges = useRef(false)
  useLayoutEffect(() => {
    pendingChanges.current = saving || queue.length > 0
  }, [saving, queue])
  const [ownersByDirection, setOwners] = useState<Partial<Record<Direction, string>>>({})
  const owner = ownersByDirection[direction] ?? ''
  const [ownerError, setOwnerError] = useState(false)
  const [previousOwner, actAs] = useState('')
  const [signedOwner, identify] = useState('')
  const [stale, markStale] = useState(false)
  useLayoutEffect(() => {
    identify(previousOwner)
    if (api) return startSession(api, { role, direction, owner: previousOwner }, identify)
  }, [role, direction, previousOwner])
  useEffect(() => {
    if (!api) return
    fail('')
    markStale(false)
    if (offline) {
      wait(false)
      return
    }
    let running: AbortController | undefined
    async function sync(background: boolean) {
      if (running || (background && AppState.currentState && AppState.currentState !== 'active')) return
      const controller = new AbortController()
      running = controller
      const { signal } = controller
      if (!background) wait(true)
      try {
        if (id) {
          const result = await getCase(id, direction, signal)
          if (!signal.aborted) setItems((old) => mergeDetail(old, result))
        } else {
          const rows = await listCases(direction, signal)
          if (!signal.aborted) {
            setItems((old) => mergeList(old, direction, rows))
            setLoaded((old) => ({ ...old, [direction]: true }))
          }
        }
        if (!signal.aborted) {
          fail('')
          markStale(false)
          setNow(Date.now())
        }
      } catch {
        if (!signal.aborted) {
          if (background) markStale(true)
          else fail('Не удалось получить данные. Проверьте подключение к API.')
        }
      } finally {
        if (!signal.aborted && !background) wait(false)
        running = undefined
      }
    }
    void sync(false)
    const refresh = () => {
      if (!pendingChanges.current) void sync(true)
    }
    const timer = setInterval(refresh, 30000)
    const subscription = AppState.addEventListener('change', (state) => {
      if (state === 'active') refresh()
    })
    return () => {
      clearInterval(timer)
      subscription.remove()
      running?.abort()
    }
  }, [id, direction, role, previousOwner, revision, offline])
  useEffect(() => {
    if (!api || offline) return
    const c = new AbortController()
    setOwnerError(false)
    sessionFetch(api + '/routing/topics', { signal: c.signal })
      .then((r) => {
        if (!r.ok) throw Error()
        return r.json()
      })
      .then((rows: { direction: Direction; owner_id: string; topic_id: string; name: string }[]) => {
        if (c.signal.aborted) return
        setTopics(Object.fromEntries(rows.map((row) => [row.topic_id, row.name])))
        const current = rows.find((r) => r.direction === direction)?.owner_id ?? ''
        if (!c.signal.aborted) setOwners((old) => ({ ...old, [direction]: current }))
      })
      .catch(() => {
        if (!c.signal.aborted) setOwnerError(true)
      })
    return () => c.abort()
  }, [direction, role, previousOwner, revision, offline])
  const owners = useMemo(
    () =>
      [
        ...new Set([
          owner,
          signedOwner,
          ...items.filter((r) => r.direction === direction).map((r) => r.owner_id),
        ]),
      ].filter((x): x is string => !!x),
    [owner, signedOwner, direction, items],
  )
  const profile = { direction, role, owner: api ? signedOwner : 'demo-' + direction }
  const c = items.find((r) => r.case_id === id && r.direction === direction)
  const listReady = !api || !!loaded[direction]
  const detailReady = c && (!api || hasDetail(c))
  const pending = queue.find((q) => q.caseId === id)
  useEffect(() => NetInfo.addEventListener((state) => setLost(state.isConnected === false)), [])
  useEffect(() => {
    const back = BackHandler.addEventListener('hardwareBackPress', () => {
      if (!id) return false
      select('')

      return true
    })
    return () => back.remove()
  }, [id])
  const sending = useRef<Queued | null>(null)
  useEffect(() => {
    if (offline || !queue.length) return
    if (api) {
      const cmd = queue.find((q) => q.delivery !== 'uncertain')
      if (!cmd || (sending.current && queue.includes(sending.current))) return
      const key = cmd.caseId
      let uncertain = false
      sending.current = cmd
      save(true)
      saveStatus(cmd)
        .then(({ row, message, saved }) => {
          setItems((old) => mergeDetail(old, row))
          if (saved) setDrafts((old) => ({ ...old, [key]: '' }))
          setNotices((old) => ({ ...old, [key]: message }))
        })
        .catch((e) => {
          uncertain = !(e instanceof RejectedChange)
          setNotices((old) => ({ ...old, [key]: uncertain ? uncertainMessage : e.message }))
        })
        .finally(() => {
          save(false)
          setQueue((old) =>
            uncertain
              ? old.map((q) => (q.caseId === key ? { ...q, delivery: 'uncertain' as const } : q))
              : old.filter((q) => q.caseId !== key),
          )
        })
      return
    }
    let current = items
    const info: Record<string, string> = {}
    const done = new Set<string>()
    for (const cmd of queue) {
      const result = applyDemo(current, { direction, owner: 'demo-' + direction, role }, cmd)
      current = result.items
      if (result.code === 200) done.add(cmd.caseId)
      info[cmd.caseId] =
        resultMessage(result.code) +
        (result.code === 409 && cmd.reason ? ' Причина сохранена в черновике.' : '')
    }
    if (done.size)
      setDrafts((old) => Object.fromEntries(Object.entries(old).filter(([key]) => !done.has(key))))
    setItems(current)
    setNotices((prev) => ({ ...prev, ...info }))
    setQueue([])
  }, [offline, queue, items, direction, role])
  async function act(next: State) {
    if (saving || !c || !detailReady || !canWrite(c, profile) || pending) return
    const cmd = makeCommand(c, next, reason)
    if (api || offline) setQueue((q) => [...q, { ...cmd, actor: profile }])
    else {
      const result = applyDemo(items, profile, cmd)
      if (result.code === 200) setReason('')
      setItems(result.items)
      setNotices({ ...notices, [id]: resultMessage(result.code) })
    }
  }
  const isOwner = role === 'product_owner'
  const label = isOwner ? 'Владелец продукта' : 'Руководитель направления'
  return (
    <View style={s.screen}>
      <View style={s.bar}>
        {id ? (
          <Pressable
            accessibilityRole="button"
            onPress={() => select('')}
            style={[s.fill, s.hit, { alignItems: 'flex-start' }]}
          >
            <Text style={s.action}>← К обращениям</Text>
          </Pressable>
        ) : (
          <Logo />
        )}
        {!!api && (
          <Refresh loading={loading} disabled={offline || saving} onPress={() => reload((n) => n + 1)} />
        )}
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Профиль"
          onPress={() => showSettings(true)}
          style={({ pressed }) => [s.hit, pressed && s.pressed]}
        >
          <View style={[s.hit, { minHeight: 36, minWidth: 36, backgroundColor: ice, borderRadius: 20 }]}>
            <Text style={[s.action, { fontSize: 14 }]}>{isOwner ? 'ВП' : 'РН'}</Text>
          </View>
        </Pressable>
      </View>
      {offline && (
        <Pressable
          accessibilityRole="button"
          onPress={() => showSettings(true)}
          style={[s.hit, { backgroundColor: '#fff4dc' }]}
        >
          <Text style={s.hint}>{lost ? 'Нет подключения' : 'Демо · без связи'}</Text>
        </Pressable>
      )}
      {ownerError && !offline && (
        <Text accessibilityRole="alert" style={[s.text, { padding: 12 }]}>
          Не удалось получить владельца. Обновите данные.
        </Text>
      )}
      {stale && !error && !offline && (
        <Text accessibilityRole="alert" style={[s.text, { padding: 12 }]}>
          Не удалось обновить данные. Показаны сохранённые значения.
        </Text>
      )}
      {!!error && (
        <Text accessibilityRole="alert" style={[s.text, { padding: 12 }]}>
          {error}
        </Text>
      )}
      <View style={[s.fill, !!id && { display: 'none' }]}>
        <Queue
          key={role + ':' + direction + ':' + previousOwner}
          items={items}
          profile={profile}
          open={select}
          queue={queue}
          notices={notices}
          ready={listReady}
          offline={offline}
          loading={loading}
          error={error}
          now={now}
        />
      </View>
      {!!id && (!c || !detailReady || (!!api && (loading || !!error))) && !error && (
        <View style={s.page}>
          <Text style={s.text}>
            {loading
              ? 'Загрузка…'
              : offline
                ? 'Карточка ещё не загружена. Восстановите связь, чтобы прочитать отзыв и изменить статус.'
                : 'Не удалось загрузить текст или историю. Обновите карточку.'}
          </Text>
        </View>
      )}
      {c && detailReady && (!api || (!error && !loading)) && (
        <TicketDetail
          key={id}
          ticket={c}
          profile={profile}
          now={now}
          topic={topics[c.topic_id]}
          notice={notices[id]}
          pending={pending}
          saving={saving}
          offline={offline}
          reason={reason}
          setReason={setReason}
          act={act}
          retry={() =>
            setQueue((old) => old.map((q) => (q === pending ? { ...q, delivery: 'retry' as const } : q)))
          }
          cancel={() => {
            setQueue((old) => old.filter((q) => q !== pending))
            setNotices((old) => ({ ...old, [id]: 'Повтор отменён. Проверьте историю обращения.' }))
          }}
          conflict={api ? undefined : () => setItems(parallelUpdate(items, profile, c))}
        />
      )}
      {settings && (
        <Sheet
          title="Профиль"
          close={() => showSettings(false)}
          footer={<Button title="Готово" primary onPress={() => showSettings(false)} />}
        >
          <Text style={s.text}>
            {label} · {directions[direction]}
          </Text>
          {!id && (
            <>
              <Text style={s.heading}>Роль</Text>
              <View style={s.wrap}>
                {(['product_owner', 'head_of_direction'] as const).map((x) => (
                  <Choice
                    key={x}
                    title={x === 'product_owner' ? 'Владелец' : 'Руководитель'}
                    active={role === x}
                    disabled={!!queue.length}
                    onPress={() => {
                      setRole(x)
                      actAs('')
                    }}
                  />
                ))}
              </View>
              <Text style={s.heading}>Направление</Text>
              <View style={s.wrap}>
                {directionIds.map((x) => (
                  <Choice
                    key={x}
                    title={directions[x]}
                    active={direction === x}
                    disabled={!!queue.length}
                    onPress={() => {
                      actAs('')
                      setDirection(x)
                    }}
                  />
                ))}
              </View>
              {!!api && isOwner && owners.length > 1 && (
                <>
                  <Text style={s.hint}>Учебный профиль владельца</Text>
                  {owners.map((x) => (
                    <Choice
                      key={x}
                      title={x}
                      disabled={!!queue.length}
                      active={x === profile.owner}
                      onPress={() => {
                        setDrafts({})
                        actAs(x)
                      }}
                    />
                  ))}
                </>
              )}
            </>
          )}
          {!!queue.length && (
            <Text style={s.hint}>До отправки изменений оставьте приложение открытым.</Text>
          )}
          {(isOwner || local) && (
            <Button
              disabled={lost}
              title={
                lost ? 'Нет подключения' : local ? 'Демо · восстановить связь' : 'Демо · отключить связь'
              }
              onPress={() => setLocal(!local)}
            />
          )}
        </Sheet>
      )}
    </View>
  )
}
