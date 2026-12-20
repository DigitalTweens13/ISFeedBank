import { useEffect, useRef, useState } from 'react'
import { prepareBatch, stageLabels, batchStage } from './batch.ts'
import { latest, maxPeriodDays, duration, type Entry } from './model.ts'
import { live, submitBatch, readBatchStatus, ReviewConflict } from './source.ts'
import { Icon, href, rangeLabel } from './ui.tsx'
import { lastBatch, rememberBatch } from './batch.ts'

// The analyst session owns the queue so switching between sections never aborts it.
export function useUpload(refresh: () => void, onImport: (rows: Entry[]) => void) {
  const [rows, setRows] = useState<Entry[]>([]),
    [message, setMessage] = useState(''),
    [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [fileName, nameFile] = useState(''),
    [drag, dragging] = useState(false)
  const [problems, issues] = useState<string[]>([])
  const [conflict, setConflict] = useState<number | null>(null)
  const [batchId, setBatchId] = useState('')
  const [status, setStatus] = useState<Awaited<ReturnType<typeof readBatchStatus>>>()
  const [statusError, setStatusError] = useState('')
  const [revision, retry] = useState(0)
  useEffect(() => {
    if (!batchId) return
    const c = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    async function poll() {
      try {
        const next = await readBatchStatus(batchId, c.signal)
        if (c.signal.aborted) return
        setStatus(next)
        setStatusError('')
        if (next.state !== 'done' && (next.state !== 'failed' || (next.progress ?? 100) < 100))
          timer = setTimeout(poll, 2500)
      } catch {
        if (!c.signal.aborted) setStatusError('Статус пакета недоступен. Обновите статус ещё раз.')
      }
    }
    void poll()
    return () => {
      c.abort()
      clearTimeout(timer)
    }
  }, [batchId, revision])
  const [skipped, setSkipped] = useState<number[]>([])
  const [confirmed, record] = useState(0)
  const [generated, generatedCount] = useState(0)
  const [attempted, attempt] = useState(false)
  const abort = useRef<AbortController | null>(null)
  useEffect(() => () => abort.current?.abort(), [])
  useEffect(() => {
    if (live) setBatchId(lastBatch())
  }, [])
  useEffect(() => {
    if (live && batchId) rememberBatch(batchId)
  }, [batchId])
  useEffect(() => {
    if (!batchId || !statusError) return
    const timer = setTimeout(() => retry((n) => n + 1), 10000)
    return () => clearTimeout(timer)
  }, [batchId, statusError, revision])
  function checkExample() {
    const example = [
      {
        review_id: 'card-01',
        text: 'Заказал карту, доставку отменили без предупреждения.',
        published_at: '2026-12-19',
        pairs: [{ topic_id: '102', sentiment: 'negative' }],
      },
      { review_id: 'card-02', published_at: '2026-12-19', pairs: [] },
    ]
    void choose(new File([JSON.stringify(example)], 'cards.json', { type: 'application/json' }))
  }
  async function choose(file?: File) {
    if (busy) return
    if (
      attempted &&
      confirmed < rows.length &&
      !window.confirm('В пакете остались неподтверждённые записи. Заменить пакет?')
    )
      return
    setConflict(null)
    setStatus(undefined)
    setStatusError('')
    setBatchId('')
    setSkipped([])
    record(0)
    generatedCount(0)
    attempt(false)
    setRows([])
    issues([])
    setError('')
    setMessage('')
    if (live) rememberBatch('')
    nameFile(file?.name ?? '')
    if (!file) return
    setBusy(true)
    try {
      const result = await prepareBatch(JSON.parse(await file.text()), !live)
      generatedCount(result.generated)
      issues(result.errors)
      setRows(result.entries)
      setMessage('Прошли проверку — ' + result.entries.length + ' · Отклонено — ' + result.errors.length)
    } catch (e) {
      setError(
        e instanceof SyntaxError ? 'Не удалось прочитать JSON. Проверьте файл.' : (e as Error).message,
      )
    } finally {
      setBusy(false)
    }
  }
  async function save(skipConflict = false) {
    if (busy || confirmed >= rows.length || skipConflict !== (conflict !== null)) return
    const batch = skipConflict ? rows.filter((_, index) => index !== conflict) : rows
    if (skipConflict && conflict !== null) {
      setSkipped((old) => [...old, rows[conflict].line ?? conflict + 1])
      setRows(batch)
      setConflict(null)
    }
    attempt(true)
    if (!live) {
      record(rows.length)
      onImport(rows)
      return
    }
    const c = new AbortController()
    abort.current = c
    setBusy(true)
    setError('')
    const accepted = batch.length
    try {
      if (accepted) {
        const id = await submitBatch(batch, c.signal)
        if (c.signal.aborted) return
        setBatchId(id)
        record(accepted)
        refresh()
      }
      setMessage(
        accepted
          ? 'Подтверждено записей — ' + accepted + '. Статус разметки показан ниже.'
          : 'Нет записей для отправки.',
      )
    } catch (e) {
      if (!c.signal.aborted) {
        const index = e instanceof ReviewConflict ? e.index : null
        setConflict(index)
        const reason =
          e instanceof TypeError
            ? 'Не получили ответ сервера. Проверьте соединение и продолжите загрузку.'
            : (e as Error).message
        setError(index === null ? reason : 'Запись ' + (batch[index]?.line ?? index + 1) + '. ' + reason)
      }
    } finally {
      if (!c.signal.aborted) {
        setBusy(false)
      }
    }
  }
  const interrupted = live && attempted && confirmed < rows.length
  useEffect(() => {
    if (!interrupted) return
    const warn = (e: BeforeUnloadEvent) => {
      e.preventDefault()
      e.returnValue = true
    }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [interrupted])
  return {
    rows,
    batchId,
    status,
    statusError,
    retry,
    confirmed,
    conflict,
    skipped,
    generated,
    busy,
    error,
    setError,
    fileName,
    drag,
    dragging,
    problems,
    message,
    choose,
    checkExample,
    save,
    interrupted,
  }
}
export function Upload({
  upload,
  snapshot,
  refresh,
}: {
  upload: ReturnType<typeof useUpload>
  snapshot: Entry[]
  refresh: () => void
}) {
  const {
    rows,
    batchId,
    status,
    statusError,
    retry,
    confirmed,
    conflict,
    skipped,
    generated,
    busy,
    error,
    setError,
    fileName,
    drag,
    dragging,
    problems,
    message,
    choose,
    checkExample,
    save,
    interrupted,
  } = upload
  const picker = useRef<HTMLInputElement>(null)
  const tracked = new Set(rows.slice(0, confirmed).map((r) => r.id))
  const batch = snapshot.filter((r) => tracked.has(r.id))
  const period = latest(batch)
  const first = batch.reduce((s, r) => (r.date < s ? r.date : s), period.to)
  if (duration(first, period.to) <= maxPeriodDays) period.from = first
  const stage = live ? (status?.state ?? 'received') : batchStage(batch, rows.length)
  return (
    <>
      <h1>Загрузка отзывов</h1>
      {batchId && !confirmed && (
        <section>
          <h2>Последняя загрузка</h2>
          <p className="note">Пакет {batchId}</p>
          {status && (
            <p className="info" role="status">
              {stageLabels[stage]}
              {status.progress !== undefined && ' · Обработано ' + status.progress + '%'}
            </p>
          )}
          {statusError && <p role="alert">{statusError}</p>}
          <button className="link" onClick={() => retry((n) => n + 1)}>
            Обновить статус <Icon id="reload" />
          </button>
        </section>
      )}
      <section className="tool">
        <h2>Импорт из JSON</h2>
        <p className="note">
          {live
            ? 'Используйте учебные отзывы. Перед сохранением система скрывает типовые номера телефонов, карт и адреса электронной почты.'
            : 'Выберите обезличенные отзывы с готовыми оценками. Они заменят текущую выборку аналитика.'}
        </p>
        <label
          className={'dropZone' + (drag ? ' dragging' : '')}
          onDragOver={(e) => {
            e.preventDefault()
            if (!busy) dragging(true)
          }}
          onDragLeave={() => dragging(false)}
          onDrop={(e) => {
            e.preventDefault()
            dragging(false)
            if (busy) return
            if (e.dataTransfer.files.length !== 1) {
              void choose()
              setError('Выберите один JSON-файл.')
              return
            }
            void choose(e.dataTransfer.files[0])
          }}
        >
          <input
            className="sr"
            type="file"
            name="batch"
            ref={picker}
            disabled={busy}
            accept=".json,application/json"
            aria-label="Выберите JSON-файл"
            onChange={(e) => {
              void choose(e.target.files?.[0])
              e.target.value = ''
            }}
          />
          <Icon id="download" />
          <strong>{fileName || 'Перетащите JSON-файл сюда'}</strong>
          <small>До 1 000 записей в одном пакете</small>
          <span>{fileName ? 'Заменить файл' : 'Выбрать файл'}</span>
        </label>
        <details className="schema">
          <summary>Требования к файлу</summary>
          <p className="note">
            Загрузите объект с массивом reviews. Для каждой записи нужны text, rating от 1 до 5 и
            published_at с часовым поясом. Укажите external_id для повторной загрузки. В демо также нужен
            массив pairs. До 1 000 записей.
          </p>
        </details>
        {!live && (
          <p className="note">
            Демо создаёт обращения по негативным оценкам тем с включённым маршрутом. Отдельные фразы
            здесь не проверяются.
          </p>
        )}
        <div className="actionRow exampleActions">
          <a href="./example.json" className="link" download>
            Скачать пример JSON <Icon id="download" />
          </a>
          {live && (
            <button
              className="secondary tryBatch"
              disabled={busy}
              onClick={async () => {
                try {
                  const res = await fetch('./example.json')
                  if (!res.ok) throw Error()
                  await choose(
                    new File([await res.blob()], 'example.json', { type: 'application/json' }),
                  )
                } catch {
                  upload.setError('Не удалось получить пример. Повторите загрузку.')
                }
              }}
            >
              Выбрать пример
            </button>
          )}
          {!live && (
            <button type="button" className="secondary tryBatch" disabled={busy} onClick={checkExample}>
              Проверить пример с ошибкой
            </button>
          )}
        </div>
        {generated > 0 && (
          <p className="info">
            Без external_id — {generated}. Для этого пакета ID назначены по содержимому и номеру строки.
            При изменении файла укажите исходные external_id, чтобы избежать дублей.
          </p>
        )}
        {message && (
          <p role="status" className="info">
            {message}
          </p>
        )}
        {!!problems.length && (
          <div role="alert" className="errors">
            {problems.map((p) => (
              <p key={p}>{p}</p>
            ))}
          </div>
        )}
        {error && <p role="alert">{error}</p>}
        {skipped.length > 0 && (
          <p className="note" role="status">
            Пропущенные строки файла — {skipped.join(', ')}.
          </p>
        )}
        {conflict !== null && (
          <>
            <p className="note">
              Замените файл или пропустите конфликтующую строку и отправьте остальные записи.
            </p>
            <div className="actionRow">
              <button
                type="button"
                className="primary"
                disabled={busy}
                onClick={() => picker.current?.click()}
              >
                Выбрать исправленный файл
              </button>
              <button
                type="button"
                className="secondary"
                disabled={busy}
                onClick={() => void save(true)}
              >
                Пропустить строку {rows[conflict]?.line}
                {rows.length > 1 ? ' и продолжить' : ''}
              </button>
            </div>
          </>
        )}
        {conflict === null && rows.length > confirmed && (
          <button className="primary" disabled={busy} onClick={() => void save()}>
            {busy
              ? 'Передаём…'
              : interrupted
                ? 'Продолжить загрузку'
                : live
                  ? 'Отправить на разметку'
                  : 'Открыть на дашборде'}
          </button>
        )}
      </section>
      {confirmed > 0 && (
        <section>
          <div className="row heading">
            <h2>Текущая загрузка</h2>
            {live && (
              <button
                className="link"
                onClick={() => {
                  retry((n) => n + 1)
                  refresh()
                }}
              >
                Обновить статус <Icon id="reload" />
              </button>
            )}
          </div>
          {batchId && (
            <p className="note">
              Пакет {batchId}
              {status?.progress !== undefined && ' · Обработано ' + status.progress + '%'}
            </p>
          )}
          {statusError && <p role="alert">{statusError}</p>}
          <p className="info" role="status">
            {interrupted ? 'Подтверждено ' + confirmed + ' из ' + rows.length : stageLabels[stage]} ·
            Готово {batch.filter((r) => r.status === 'completed').length} из {rows.length}
          </p>
          {live && stage === 'done' && batch.length === rows.length && (
            <div className="batchNext">
              <strong>{rangeLabel(period)}</strong>
              <a className="link" href={href('overview', period)}>
                К аналитике за период <Icon id="arrow" />
              </a>
              <a className="link" href={href('reviews', period)}>
                Открыть реестр за период <Icon id="arrow" />
              </a>
            </div>
          )}
          {batch
            .filter((r) => r.status === 'failed')
            .map((r) => (
              <p key={r.id} role="alert">
                Ошибка разметки отзыва {r.id}
              </p>
            ))}
          <p className="note">
            {live
              ? 'Статус разметки обновляется автоматически.'
              : 'В демонстрации использована загруженная разметка.'}
          </p>
        </section>
      )}
    </>
  )
}
