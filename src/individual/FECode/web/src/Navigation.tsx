import { useRef } from 'react'
import { type Direction } from '../mobile/flow.ts'
import { href, Icon } from './ui.tsx'
import { Account, names, type Session } from './Session.tsx'
import { live } from './source.ts'
import type { Filter } from './model.ts'

type Role = Session['role']
type Scope = { role: 'cx_analyst'; filter?: Filter } | { role: Exclude<Role, 'cx_analyst'> }
function destinations(scope: Scope) {
  if (scope.role === 'cx_analyst') {
    const link = (page: string) => (scope.filter ? href(page, scope.filter) : '#' + page)
    return {
      home: link('overview'),
      register: link('reviews'),
      upload: link('upload'),
    }
  }
  if (scope.role === 'admin') return { home: '#routes', register: '#settings' }
  return { home: '#desk', register: '#cases' }
}
const sections = {
  cx_analyst: ['Аналитика', 'Отзывы', 'Загрузить отзывы'],
  product_owner: ['Обзор', 'Обращения'],
  head_of_direction: ['Обзор', 'Обращения', 'Эскалации'],
  admin: ['Направления', 'Реестр тем'],
} as const
const guidance: Record<Role, readonly string[]> = {
  cx_analyst: [
    'Выберите отзывы или обработку обращений. У каждой вкладки свой период. Кнопка «Выгрузить отчёт» сохраняет сводку открытой вкладки в CSV.',
    'Поиск работает по тексту отзывов с учётом выбранных дат и темы.',
    'Выберите файл с отзывами и проверьте его перед загрузкой.',
  ],
  product_owner: [
    'На обзоре показаны ваши обращения. Просроченные входят в число ожидающих первой реакции.',
    'Статус меняет назначенный владелец. Фильтр «Была эскалация» показывает обращения, переданные руководителю, даже если их уже взяли в работу.',
  ],
  head_of_direction: [
    'Проверьте сроки первой реакции и последние события своего направления.',
    'Откройте карточку, чтобы проверить срок и владельца. Руководителю доступен только просмотр.',
    'Выберите «Ждут реакции», чтобы увидеть активные эскалации. В «Есть реакция» остаются обращения, которые владелец уже взял в работу.',
  ],
  admin: [
    'Сравните владельцев и сроки первой реакции. Чтобы изменить маршрут, нажмите «Настроить» в строке направления.',
    'Выберите тему. Для тем с продуктовым направлением можно настроить создание обращений. Изменения действуют только для новых обращений.',
  ],
}
function Help({ role }: { role: Role }) {
  const modal = useRef<HTMLDialogElement>(null)
  return (
    <>
      <button
        className="helpButton"
        aria-haspopup="dialog"
        aria-label="Справка"
        title="Справка"
        onClick={() => modal.current?.showModal()}
      >
        <Icon id="help" />
      </button>
      <dialog ref={modal} className="siteHelp" aria-labelledby="help-title">
        <div className="row">
          <h2 id="help-title">Справка</h2>
          <button className="close" aria-label="Закрыть" onClick={() => modal.current?.close()}>
            <Icon id="close" />
          </button>
        </div>
        <p className="helpRole">{names[role]}</p>
        {sections[role].map((title, i) => (
          <div key={title}>
            <h3>{title}</h3>
            <p>{guidance[role][i]}</p>
          </div>
        ))}
        <small>
          {live
            ? 'Данные локального API. Вход через банк имитируется.'
            : 'Деморежим. Изменения сохраняются до перезагрузки страницы.'}
        </small>
      </dialog>
    </>
  )
}

type HeaderProps = Scope & {
  direction?: Direction
  current: string
  busy: boolean
  refresh: () => void
  logout: (switchRole?: boolean) => void
}
export function Header(props: HeaderProps) {
  const { current, role, busy, refresh, logout } = props
  const { home, register, upload } = destinations(props)
  const at = (url: string) => url.split('?')[0] === '#' + current
  const analyst = role === 'cx_analyst'
  const head = role === 'head_of_direction'
  const active = at(home) || (analyst && current === 'reports') ? 0 : at(register) ? 1 : 2
  return (
    <header className="appHeader">
      <button className="skip" onClick={() => document.getElementById('main-content')?.focus()}>
        К содержимому
      </button>
      <div className="wrap">
        <a href={home} className="brand" translate="no">
          <img src="./logo.svg" alt="" width="35" height="35" />
          ISFeedBank
        </a>
        <nav
          aria-label="Разделы"
          className={analyst ? 'siteNav analystNav' : head ? 'siteNav headNav' : 'siteNav twoTabs'}
        >
          <span
            className="indicator"
            aria-hidden="true"
            style={{ transform: 'translateX(' + active * 100 + '%)' }}
          />
          <a href={home} aria-current={active === 0 ? 'page' : undefined}>
            {sections[role][0]}
          </a>
          <a
            href={register}
            onClick={role === 'admin' && at(register) ? (event) => event.preventDefault() : undefined}
            aria-current={active === 1 ? 'page' : undefined}
          >
            {sections[role][1]}
          </a>
          {analyst ? (
            <a
              href={upload}
              aria-label="Загрузить отзывы"
              aria-current={active === 2 ? 'page' : undefined}
            >
              <span>
                Загрузить<span className="uploadSuffix"> отзывы</span>
              </span>
            </a>
          ) : head ? (
            <a href="#escalations" aria-current={active === 2 ? 'page' : undefined}>
              {sections[role][2]}
            </a>
          ) : null}
        </nav>
        <div className="userTools">
          {live && (
            <button
              className="helpButton"
              disabled={busy}
              onClick={refresh}
              aria-label="Обновить данные API"
              title="Обновить данные API"
            >
              <Icon id="reload" />
            </button>
          )}
          <Help role={role} />
          <Account role={role} direction={props.direction} logout={logout} />
        </div>
      </div>
    </header>
  )
}
