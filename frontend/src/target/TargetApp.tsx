import { useEffect, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import {
  BarChart3, BookOpen, ChefHat, ClipboardList, Delete, History, LogOut,
  Monitor, Smartphone, Users, UtensilsCrossed, WifiOff,
} from 'lucide-react'
import { Empty, Failure, Loading, message } from '../ui'
import { ApiError, auth } from './api'
import type { Module, Session } from './api'
import { usePolling } from './usePolling'
import { OrderWorkspace } from './orders/OrderWorkspace'
import { WaiterWorkspace } from './waiter/WaiterWorkspace'
import { KitchenWorkspace } from './kitchen/KitchenWorkspace'

const modules = {
  POS: { name: 'Касса', icon: Monitor },
  Waiter: { name: 'Официант', icon: Smartphone },
  Kitchen: { name: 'Кухня', icon: ChefHat },
  Office: { name: 'Управление', icon: BarChart3 },
} satisfies Record<Module, { name: string; icon: typeof Monitor }>
const moduleNames = Object.keys(modules) as Module[]
const roleNames = { ADMIN: 'Администратор', WAITER: 'Официант', COOK: 'Повар' }

function Brand() {
  return <span className="brand"><UtensilsCrossed size={21} aria-hidden="true" />RestoFlow</span>
}

function SignIn({ login }: { login: (pin: string, module: Module) => Promise<void> }) {
  const [module, setModule] = useState<Module>('POS')
  const [pin, setPin] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [retryUntil, setRetryUntil] = useState(0)

  useEffect(() => {
    if (!retryUntil) return
    const timer = window.setTimeout(() => setRetryUntil(0), Math.max(0, retryUntil - Date.now()))
    return () => window.clearTimeout(timer)
  }, [retryUntil])

  function changePin(value: string) {
    setPin(value.replace(/[^0-9]/g, '').slice(0, 4))
    if (!retryUntil) setError('')
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy || retryUntil || pin.length !== 4) return
    setBusy(true)
    setError('')
    setPin('')
    try {
      await login(pin, module)
    } catch (failure) {
      setError(message(failure))
      if (failure instanceof ApiError && failure.status === 429 && failure.retryAfter) {
        setRetryUntil(Date.now() + failure.retryAfter * 1000)
      }
    } finally {
      setBusy(false)
    }
  }

  return <main className="entry">
    <form className="login-panel panel" onSubmit={submit}>
      <Brand />
      <h1>Вход в систему</h1>
      <fieldset className="login-fields" disabled={busy}>
        <legend>Рабочий модуль</legend>
        <div className="module-options">
          {moduleNames.map(value => {
            const Icon = modules[value].icon
            return <label className="module-option" key={value}>
              <input type="radio" name="module" value={value} checked={value === module}
                onChange={() => { setModule(value); changePin('') }} />
              <span><Icon size={18} aria-hidden="true" />{modules[value].name}</span>
            </label>
          })}
        </div>
        <label className="pin-label" htmlFor="pin">Персональный PIN</label>
        <input id="pin" className="pin-input" type="password" inputMode="none" autoComplete="off"
          value={pin} onChange={event => changePin(event.target.value)} aria-invalid={Boolean(error)}
          aria-describedby={error ? 'pin-error' : undefined} />
        <div className="keypad" role="group" aria-label="Цифровая клавиатура">
          {'123456789'.split('').map(digit =>
            <button type="button" className="button key" key={digit} onClick={() => changePin(pin + digit)}>{digit}</button>)}
          <button type="button" className="button key clear-key" onClick={() => changePin('')}>Очистить</button>
          <button type="button" className="button key" onClick={() => changePin(pin + '0')}>0</button>
          <button type="button" className="button key" aria-label="Удалить последнюю цифру"
            onClick={() => changePin(pin.slice(0, -1))}><Delete size={21} aria-hidden="true" /></button>
        </div>
        {error && <div id="pin-error"><Failure text={error} /></div>}
        <button className="button primary" disabled={pin.length !== 4 || !!retryUntil} type="submit">
          {busy ? 'Вход…' : 'Войти'}
        </button>
      </fieldset>
    </form>
  </main>
}

function Section({ title, children }: { title: string; children?: ReactNode }) {
  return <section className="panel work-panel" aria-label={title}><h2>{title}</h2>{children}</section>
}

const officeSections = [
  { title: 'Отчёты', icon: BarChart3 }, { title: 'Меню', icon: BookOpen },
  { title: 'Сотрудники', icon: Users }, { title: 'История заказов', icon: History },
  { title: 'Стоп-лист', icon: UtensilsCrossed }, { title: 'Журнал аудита', icon: ClipboardList },
]

function OfficeShell() {
  const [selected, setSelected] = useState(0)
  return <div className="office-layout">
    <nav className="panel office-navigation" aria-label="Разделы управления">
      {officeSections.map(({ title, icon: Icon }, index) =>
        <button type="button" key={title} aria-current={index === selected ? 'page' : undefined}
          className="button" onClick={() => setSelected(index)}>
          <Icon size={18} aria-hidden="true" />{title}
        </button>)}
    </nav>
    <Section title={officeSections[selected].title}><Empty>Раздел ещё не подключён.</Empty></Section>
  </div>
}

function Workspace({ session, stale, logout }: { session: Session; stale: boolean; logout: () => Promise<void> }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const { name, icon: Icon } = modules[session.module]

  async function leave() {
    setBusy(true)
    setError('')
    try {
      await logout()
    } catch (failure) {
      setError(message(failure))
    } finally {
      setBusy(false)
    }
  }

  return <div className={`workspace ${session.module.toLowerCase()}`}>
    <header className="topbar">
      <Brand />
      <div className="identity"><strong>{session.display_name}</strong><span>{roleNames[session.role]}</span></div>
      <button type="button" className="button logout" disabled={busy} onClick={() => void leave()}>
        <LogOut size={18} aria-hidden="true" />{busy ? 'Выход…' : 'Выйти'}
      </button>
    </header>
    <main className="workspace-content">
      {(session.module === 'Kitchen' || session.module === 'Office') && <h1><Icon size={24} aria-hidden="true" />{name}</h1>}
      {stale && <div className="connection" role="status"><WifiOff size={18} aria-hidden="true" />
        Связь прервана. Данные могли устареть.
      </div>}
      {error && <Failure text={error} />}
      {session.module === 'POS' && <OrderWorkspace session={session} />}
      {session.module === 'Waiter' && <WaiterWorkspace session={session} />}
      {session.module === 'Kitchen' && <KitchenWorkspace session={session} />}
      {session.module === 'Office' && <OfficeShell />}
    </main>
  </div>
}

export function TargetApp() {
  const session = usePolling(auth.me)
  const current = session.snapshot?.value
  if (current) {
    return <Workspace key={`${current.id}:${current.module}:${current.role}`} session={current}
      stale={!session.fresh && !!session.error} logout={() => session.during(auth.logout, { clearOnSuccess: true })} />
  }
  if (session.error instanceof ApiError && session.error.status === 401) {
    return <SignIn login={(pin, module) => session.during(() => auth.login(pin, module))} />
  }
  return <main className="entry"><div className="panel login-panel">
    <Brand />
    {session.error ? <Failure text={message(session.error)} retry={session.refresh} /> : <Loading />}
  </div></main>
}
