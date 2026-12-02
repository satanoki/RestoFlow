import { useEffect, useState } from 'react'
import { BarChart3, CheckCircle2, ChefHat, ClipboardList, LayoutDashboard, LogOut, Menu as MenuIcon, Moon, Sun, Users, UtensilsCrossed, X } from 'lucide-react'
import { api, roles } from './api'
import type { Order, Role, Session, User } from './api'
import { Dashboard } from './Dashboard'
import { Menu, Staff } from './Management'
import { Composer, Kitchen, OrderDetail, Orders, Tables } from './Orders'
import { Failure, Loading, message, useData } from './ui'

const navigation = [
  { id: 'overview', label: 'Обзор', icon: LayoutDashboard, roles: ['admin', 'waiter'] },
  { id: 'tables', label: 'Столы', icon: UtensilsCrossed, roles: ['admin', 'waiter'] },
  { id: 'orders', label: 'Заказы', icon: ClipboardList, roles: ['admin', 'waiter'] },
  { id: 'kitchen', label: 'Кухня', icon: ChefHat, roles: ['admin', 'cook'] },
  { id: 'menu', label: 'Меню', icon: MenuIcon, roles: ['admin'] },
  { id: 'reports', label: 'Отчёты', icon: BarChart3, roles: ['admin', 'waiter'] },
  { id: 'staff', label: 'Сотрудники', icon: Users, roles: ['admin'] },
] as const
type Screen = typeof navigation[number]['id']
type Overlay = { type: 'detail'; id: number } | { type: 'composer'; table?: number; order?: Order }

function defaultScreen(role: Role): Screen {
  return role === 'cook' ? 'kitchen' : 'overview'
}

function screenFor(role: Role): Screen {
  const match = navigation.find(item => '#' + item.id === location.hash && item.roles.some(value => value === role))
  return match?.id ?? defaultScreen(role)
}

function Brand() {
  return <div className="brand"><span><UtensilsCrossed size={21} /></span><strong>RestoFlow</strong></div>
}

function SignIn({ signedIn, toggleTheme, dark }: { signedIn: (user: User) => void; toggleTheme: () => void; dark: boolean }) {
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    setBusy(true)
    setError('')
    try {
      const result = await api<{ user: User }>('session/', 'POST', { username: form.get('username'), password: form.get('password') })
      signedIn(result.user)
    } catch (error) { setError(message(error)) }
    finally { setBusy(false) }
  }
  return <main className="login">
    <button className="icon-button theme-corner" onClick={toggleTheme} aria-label={dark ? 'Светлая тема' : 'Тёмная тема'}>{dark ? <Sun size={20} /> : <Moon size={20} />}</button>
    <div className="panel login-panel"><Brand /><h1>Вход в систему</h1>
      <form className="stack-form" onSubmit={submit}>
        {error && <Failure text={error} />}
        <label>Логин<input name="username" autoComplete="username" required autoFocus /></label>
        <label>Пароль<input name="password" type="password" autoComplete="current-password" required /></label>
        <button className="button primary" disabled={busy}>{busy ? 'Вход…' : 'Войти'}</button>
      </form>
    </div>
  </main>
}

function Workspace({ user, session, signedOut, dark, toggleTheme }: {
  user: User; session: Session; signedOut: () => void; dark: boolean; toggleTheme: () => void
}) {
  const [screen, setScreen] = useState(() => screenFor(user.role))
  const [sidebar, setSidebar] = useState(false)
  const [overlay, setOverlay] = useState<Overlay>()
  const [revision, setRevision] = useState(0)
  const [toast, setToast] = useState<{ text: string; error: boolean }>()
  const [leaving, setLeaving] = useState(false)
  useEffect(() => {
    const sync = () => { setScreen(screenFor(user.role)); setSidebar(false); setOverlay(undefined) }
    addEventListener('hashchange', sync)
    return () => removeEventListener('hashchange', sync)
  }, [user.role])
  useEffect(() => {
    if (!toast) return
    const id = setTimeout(() => setToast(undefined), 4500)
    return () => clearTimeout(id)
  }, [toast])

  const changed = (text: string) => { setRevision(value => value + 1); setToast({ text, error: false }) }
  const open = (id: number) => setOverlay({ type: 'detail', id })
  const create = (table?: number) => setOverlay({ type: 'composer', table })
  async function leave() {
    setLeaving(true)
    try { await api('logout/', 'POST'); signedOut() }
    catch (error) { setToast({ text: message(error), error: true }); setLeaving(false) }
  }
  return <div className="workspace">
    {sidebar && <button className="scrim" onClick={() => setSidebar(false)} aria-label="Закрыть навигацию" />}
    <aside className={'sidebar ' + (sidebar ? 'visible' : '')}>
      <Brand />
      <nav aria-label="Основная навигация">{navigation.filter(item => item.roles.some(role => role === user.role)).map(({ id, label, icon: Icon }) =>
        <a key={id} href={'#' + id} className={screen === id ? 'selected' : ''} aria-current={screen === id ? 'page' : undefined}
          onClick={() => setSidebar(false)}><Icon size={19} /><span>{label}</span></a>)}</nav>
      <div className="sidebar-bottom"><span className="avatar">{user.name[0]?.toUpperCase()}</span><div><strong>{user.name}</strong><small>{roles[user.role]}</small></div>
        <button className="icon-button" disabled={leaving} onClick={() => void leave()} aria-label="Выйти"><LogOut size={18} /></button></div>
    </aside>
    <main className="workspace-main">
      <div className="topbar"><button className="icon-button mobile-menu" onClick={() => setSidebar(!sidebar)} aria-label="Открыть навигацию" aria-expanded={sidebar}><MenuIcon size={22} /></button>
        <span>{navigation.find(item => item.id === screen)?.label}</span>
        <button className="icon-button theme-button" onClick={toggleTheme} aria-label={dark ? 'Светлая тема' : 'Тёмная тема'} title={dark ? 'Светлая тема' : 'Тёмная тема'}>{dark ? <Sun size={19} /> : <Moon size={19} />}</button></div>
      <div className="content">
        {(screen === 'overview' || screen === 'reports') && <Dashboard key={screen} today={session.today} revision={revision} open={open} create={() => create()} overview={screen === 'overview'} />}
        {screen === 'tables' && <Tables revision={revision} open={open} create={create} />}
        {screen === 'orders' && <Orders revision={revision} open={open} create={() => create()} zone={session.timezone} />}
        {screen === 'kitchen' && <Kitchen revision={revision} changed={changed} open={open} zone={session.timezone} />}
        {screen === 'menu' && <Menu revision={revision} changed={changed} />}
        {screen === 'staff' && <Staff revision={revision} changed={changed} />}
      </div>
    </main>
    {overlay?.type === 'detail' && <OrderDetail key={overlay.id} id={overlay.id} user={user} zone={session.timezone} revision={revision}
      changed={changed} close={() => setOverlay(undefined)} edit={order => setOverlay({ type: 'composer', order })} />}
    {overlay?.type === 'composer' && <Composer initialTable={overlay.table} order={overlay.order}
      close={() => overlay.order ? open(overlay.order.id) : setOverlay(undefined)} saved={order => {
        changed(overlay.order ? 'Состав заказа сохранён.' : 'Заказ создан.')
        open(order.id)
      }} />}
    {toast && <div className={'toast ' + (toast.error ? 'toast-error' : '')} role={toast.error ? 'alert' : 'status'}>
      {!toast.error && <CheckCircle2 size={19} />}<span>{toast.text}</span><button className="icon-button" onClick={() => setToast(undefined)} aria-label="Скрыть уведомление"><X size={17} /></button></div>}
  </div>
}

export default function App() {
  const session = useData<Session>('session/')
  const [override, setUser] = useState<User | null>()
  const [dark, setDark] = useState(() => {
    const value = localStorage.getItem('restoflow-theme')
    return value ? value === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches
  })
  useEffect(() => {
    document.documentElement.dataset.theme = dark ? 'dark' : 'light'
    localStorage.setItem('restoflow-theme', dark ? 'dark' : 'light')
  }, [dark])
  const theme = { dark, toggleTheme: () => setDark(value => !value) }
  if (!session.data) return <main className="login">{session.error ? <Failure text={session.error} retry={session.reload} /> : <Loading />}</main>
  const user = override === undefined ? session.data.user : override
  return user ? <Workspace key={user.id} user={user} session={session.data} signedOut={() => { history.replaceState(null, '', location.pathname); setUser(null) }} {...theme} />
    : <SignIn signedIn={setUser} {...theme} />
}
