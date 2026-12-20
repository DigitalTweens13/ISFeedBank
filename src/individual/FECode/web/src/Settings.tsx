import { useEffect, useRef, useState } from 'react'
import { directions, routeIssue, type Route } from '../mobile/flow.ts'
import { saveRoute } from './desk.ts'
import { live } from './source.ts'
import { replaceHash } from './Workspace.tsx'
import { Icon } from './ui.tsx'

export function Settings({
  routes,
  onUpdate,
  initialTopic,
  lock,
  markDirty,
  onReload,
}: {
  initialTopic: string | null
  markDirty: (hash: string | null) => void
  lock: (hash: string | null) => void
  onReload: () => void
  routes: Route[]
  onUpdate: (r: Route) => void
}) {
  const id =
    initialTopic ?? routes.find((r) => r.allowed_direction)?.topic_id ?? routes[0]?.topic_id ?? ''
  const [saving, setSaving] = useState(false),
    [notice, info] = useState(''),
    [error, fail] = useState<ReturnType<typeof routeIssue>>()
  const [saveError, showError] = useState('')
  const original = routes.find((r) => r.topic_id === id)
  const [draft, setDraft] = useState<Route | null>(null)
  const current = draft ?? original
  const confirm = useRef<HTMLDialogElement>(null)
  const controller = useRef<AbortController | null>(null)
  useEffect(() => () => controller.current?.abort(), [])
  const allowed = original?.allowed_direction
  function reset() {
    showError('')
    markDirty(null)
    setDraft(null)
    info('')
    fail(undefined)
  }
  function edit(part: Partial<Route>) {
    if (!current) return
    const next = { ...current, ...part }
    const changed =
      original &&
      (['direction', 'owner_id', 'reaction_hours', 'auto_create_case'] as const).some(
        (key) => next[key] !== original[key],
      )
    markDirty(changed ? location.hash : null)
    if (!changed) showError('')
    setDraft(changed ? next : null)
    fail(undefined)
    info('')
  }
  function field(name: NonNullable<typeof error>['field']) {
    const invalid = error?.field === name
    return { name, 'aria-invalid': invalid, 'aria-describedby': invalid ? 'route-error' : undefined }
  }
  function warning(name: NonNullable<typeof error>['field']) {
    return (
      error?.field === name && (
        <small id="route-error" role="alert">
          {error.message}
        </small>
      )
    )
  }
  async function save() {
    if (!current || !original || saving) return
    showError('')
    lock(location.hash)
    setSaving(true)
    const c = new AbortController()
    controller.current = c
    try {
      const saved = live ? await saveRoute(current, original, c.signal) : current
      if (!c.signal.aborted) {
        markDirty(null)
        onUpdate(saved)
        setDraft(null)
        info('Маршрут сохранён. Изменения действуют для новых обращений.')
      }
    } catch (e) {
      if (!c.signal.aborted) showError((e as Error).message)
    } finally {
      confirm.current?.close()
      lock(null)
      if (!c.signal.aborted) setSaving(false)
    }
  }
  return (
    <>
      <a className="link back" href="#routes">
        <Icon id="back" />К направлениям
      </a>
      <h1>Реестр тем</h1>
      <div className="twocol admin">
        <section>
          <h2>Темы</h2>
          <p className="note">Автоматическое создание обращений</p>
          <label className="field topicPicker">
            Выберите тему
            <select
              value={id}
              disabled={saving}
              onChange={(e) => replaceHash('#settings?topic=' + encodeURIComponent(e.target.value))}
            >
              {!current && <option value="">Выберите тему</option>}
              {routes.map((r) => (
                <option value={r.topic_id} key={r.topic_id}>
                  {r.name} · {r.auto_create_case ? r.reaction_hours + ' ч' : 'Выкл.'}
                </option>
              ))}
            </select>
          </label>
          <div className="topicList">
            {routes.map((r) => (
              <button
                key={r.topic_id}
                disabled={saving}
                aria-pressed={id === r.topic_id}
                onClick={() => {
                  if (r.topic_id !== id) replaceHash('#settings?topic=' + encodeURIComponent(r.topic_id))
                }}
              >
                <span>{r.name}</span>
                <small>{r.auto_create_case ? r.reaction_hours + ' ч' : 'Выкл.'}</small>
              </button>
            ))}
          </div>
        </section>
        {!current && (
          <section>
            <h2>Тема недоступна</h2>
            <p role="alert" className="note">
              {routes.length ? 'Выберите другую тему из реестра.' : 'Справочник тем пуст.'}
            </p>
          </section>
        )}
        {current && (
          <section key={id}>
            <h2>{current.name}</h2>
            <p className="note">Тема № {id}</p>
            {!allowed ? (
              <div className="info">
                Тема доступна в аналитике. Для неё в текущей версии нет продуктового направления.
              </div>
            ) : (
              <form
                className="settings"
                onSubmit={(e) => {
                  e.preventDefault()
                  const issue = routeIssue(current)
                  if (issue) {
                    fail(issue)
                    ;(e.currentTarget.elements.namedItem(issue.field) as HTMLElement)?.focus()
                  } else confirm.current?.showModal()
                }}
              >
                <div className="fixedDirection">
                  <span>Продуктовое направление</span>
                  {current.direction === allowed ? (
                    <strong>{directions[allowed]}</strong>
                  ) : (
                    <button
                      className="link"
                      type="button"
                      disabled={saving}
                      {...field('direction')}
                      onClick={() => edit({ direction: allowed })}
                    >
                      Привязать к направлению «{directions[allowed]}»
                    </button>
                  )}
                  {warning('direction')}
                </div>
                <label className="field">
                  ID владельца направления
                  <input
                    disabled={saving}
                    {...field('owner_id')}
                    value={current.owner_id ?? ''}
                    onChange={(e) => edit({ owner_id: e.target.value })}
                    autoComplete="off"
                  />
                  <small>Идентификатор сотрудника без пробелов</small>
                  {warning('owner_id')}
                </label>
                <label className="field">
                  Срок первой реакции, ч
                  <input
                    disabled={saving}
                    type="number"
                    step="any"
                    {...field('reaction_hours')}
                    value={current.reaction_hours || ''}
                    onChange={(e) => edit({ reaction_hours: Number(e.target.value) })}
                  />
                  <small>Целое число часов от создания обращения. По умолчанию 24 ч.</small>
                  {warning('reaction_hours')}
                </label>
                <label className="toggle">
                  <input
                    disabled={saving}
                    type="checkbox"
                    checked={current.auto_create_case}
                    onChange={(e) => edit({ auto_create_case: e.target.checked })}
                  />
                  Создавать обращения по жалобам
                </label>

                {saveError && (
                  <div className="notice" role="alert">
                    {saveError} Черновик остался в форме.{' '}
                    <button type="button" onClick={onReload}>
                      Отбросить черновик и перечитать данные
                    </button>
                  </div>
                )}
                {notice && (
                  <p role="status" className="info">
                    {notice}
                  </p>
                )}
                <div className="actionRow">
                  <button className="primary" disabled={saving || !draft}>
                    {saving ? 'Сохранение…' : 'Сохранить маршрут'}
                  </button>
                  {draft && original && (
                    <button type="button" className="link" disabled={saving} onClick={reset}>
                      Отменить
                    </button>
                  )}
                </div>
              </form>
            )}
            <dialog
              onCancel={(e) => {
                if (saving) e.preventDefault()
              }}
              ref={confirm}
              aria-labelledby="confirm-title"
            >
              <div className="row">
                <h2 id="confirm-title">Сохранить изменения?</h2>
                <button
                  disabled={saving}
                  className="close"
                  aria-label="Отменить"
                  onClick={() => confirm.current?.close()}
                >
                  <Icon id="close" />
                </button>
              </div>
              <p className="note">{current.name} · Только для новых обращений</p>
              {original && (
                <div className="routeChanges">
                  {current.direction !== original.direction && current.direction && (
                    <p>Направление — {directions[current.direction]}</p>
                  )}
                  {current.owner_id !== original.owner_id && (
                    <p>
                      Владелец — {original.owner_id ?? 'не назначен'} →{' '}
                      <strong>{current.owner_id}</strong>
                    </p>
                  )}
                  {current.reaction_hours !== original.reaction_hours && (
                    <p>
                      Первая реакция — {original.reaction_hours} ч →{' '}
                      <strong>{current.reaction_hours} ч</strong>
                    </p>
                  )}
                  {current.auto_create_case !== original.auto_create_case && (
                    <p>
                      Создание обращений —{' '}
                      <strong>{current.auto_create_case ? 'включить' : 'выключить'}</strong>
                    </p>
                  )}
                </div>
              )}
              <button disabled={saving} className="primary" onClick={save}>
                {saving ? 'Сохранение…' : 'Подтвердить'}
              </button>
            </dialog>
          </section>
        )}
      </div>
    </>
  )
}
