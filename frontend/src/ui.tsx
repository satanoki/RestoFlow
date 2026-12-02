import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { AlertCircle, ChevronLeft, ChevronRight, Inbox, X } from 'lucide-react'
import { api, statuses } from './api'
import type { Status } from './api'

export function useData<T>(path: string, revision = 0, interval = 0) {
  const [state, setState] = useState<{ path: string; data?: T; error?: string }>({ path: '' })
  const [retry, setRetry] = useState(0)
  useEffect(() => {
    let controller: AbortController | undefined
    async function load() {
      if (controller) return
      const request = new AbortController()
      controller = request
      try {
        const data = await api<T>(path, 'GET', undefined, request.signal)
        if (!request.signal.aborted) setState({ path, data })
      } catch (error) {
        if (!request.signal.aborted) setState(old => ({ path, data: old.path === path ? old.data : undefined,
          error: message(error) }))
      } finally {
        if (controller === request) controller = undefined
      }
    }
    void load()
    const timer = interval ? window.setInterval(load, interval) : undefined
    return () => { controller?.abort(); window.clearInterval(timer) }
  }, [path, revision, interval, retry])
  return {
    data: state.path === path ? state.data : undefined,
    error: state.path === path ? state.error : undefined,
    reload: () => setRetry(value => value + 1),
  }
}

export function message(error: unknown) {
  return error instanceof Error ? error.message : 'Не удалось выполнить действие.'
}

export function Heading({ title, children }: { title: string; children?: ReactNode }) {
  return <header className="page-heading"><h1>{title}</h1>{children}</header>
}

export function Failure({ text, retry }: { text: string; retry?: () => void }) {
  return <div className="failure" role="alert"><AlertCircle size={18} /><span>{text}</span>
    {retry && <button className="button secondary small" onClick={retry}>Повторить</button>}</div>
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty"><Inbox size={25} /><p>{children}</p></div>
}

export function Loading() {
  return <p className="loading" role="status">Загрузка…</p>
}

export function Badge({ status }: { status: Status }) {
  return <span className={'badge status-' + status}><i />{statuses[status]}</span>
}

export function Pages({ page, count, onPage }: { page: number; count: number; onPage: (page: number) => void }) {
  const last = Math.max(1, Math.ceil(count / 25))
  if (last === 1 && page === 1) return null
  return <div className="pages">
    <button className="icon-button" disabled={page === 1} aria-label="Предыдущая страница" onClick={() => onPage(page - 1)}><ChevronLeft size={18} /></button>
    <span>{page} / {last}</span>
    <button className="icon-button" disabled={page >= last} aria-label="Следующая страница" onClick={() => onPage(page + 1)}><ChevronRight size={18} /></button>
  </div>
}

export function Modal({ title, close, children, wide = false }:
  { title: string; close: () => void; children: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const dialog = ref.current
    dialog?.showModal()
    return () => dialog?.close()
  }, [])
  return <dialog ref={ref} className={wide ? 'modal wide' : 'modal'} aria-label={title} onCancel={event => {
    event.preventDefault()
    close()
  }}>
    <div className="modal-heading"><h2>{title}</h2><button className="icon-button" aria-label="Закрыть" onClick={close}><X size={21} /></button></div>
    {children}
  </dialog>
}

export function Search({ value, change, placeholder }: { value: string; change: (text: string) => void; placeholder: string }) {
  return <input type="search" aria-label={placeholder} placeholder={placeholder} value={value} onChange={event => change(event.target.value)} />
}
