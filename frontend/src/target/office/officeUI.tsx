import { useCallback, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { Empty, Failure, Loading, message } from '../../ui'
import { read } from '../api'
import { usePolling } from '../usePolling'

const moscowDate = new Intl.DateTimeFormat('ru-RU', {
  timeZone: 'Europe/Moscow', dateStyle: 'short', timeStyle: 'short',
})
const percentFormat = new Intl.NumberFormat('ru-RU', { style: 'percent', maximumFractionDigits: 2 })

export const timeLabel = (timestamp: string) => moscowDate.format(new Date(timestamp))
export const dateLabel = (date: string) => date.split('-').reverse().join('.')
export const percentLabel = (basisPoints: number) => percentFormat.format(basisPoints / 10000)

export function useOfficeData<T>(path: `${string}/`, query = '') {
  const load = useCallback((signal: AbortSignal) =>
    read<T>(query ? `${path}?${query}` : path, signal), [path, query])
  return usePolling(load)
}

export function OfficeResult<T>({ result, children }: {
  result: ReturnType<typeof useOfficeData<T>>
  children: (value: T) => ReactNode
}) {
  const snapshot = result.snapshot
  return <>
    {!!result.error && <Failure text={snapshot ? `Данные могли устареть. ${message(result.error)}` : message(result.error)}
      retry={result.refresh} />}
    {snapshot ? children(snapshot.value) : !result.error && <Loading />}
  </>
}

export function DateFields({ required = false }: { required?: boolean }) {
  return <>
    <label>Начальная дата<input type="date" name="start" required={required} /></label>
    <label>Конечная дата<input type="date" name="end" required={required} /></label>
  </>
}

export function OfficeFilters({ children, apply }: { children: ReactNode; apply: (query: string) => void }) {
  const [error, setError] = useState('')
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const query = new URLSearchParams()
    new FormData(event.currentTarget).forEach((value, key) => {
      if (typeof value === 'string' && value.trim()) query.set(key, value.trim())
    })
    const start = query.get('start') ?? ''
    const end = query.get('end') ?? ''
    if (Boolean(start) !== Boolean(end) || (start && start > end)) {
      setError('Укажите обе даты. Конечная дата должна быть не раньше начальной.')
      return
    }
    setError('')
    apply(query.toString())
  }
  return <>
    <form className="panel office-filters" aria-label="Фильтры" onSubmit={submit}>
      {children}
      <button type="submit" className="button primary">Применить</button>
    </form>
    {error && <Failure text={error} />}
  </>
}

export function IdField({ name, label }: { name: string; label: string }) {
  return <label>{label}<input name={name} inputMode="numeric" pattern="[0-9]+" maxLength={19} /></label>
}

export function OfficeTable({ headers, children, label }: {
  headers: string[]
  children: ReactNode
  label: string
}) {
  return <div className="office-table-scroll" tabIndex={0} role="region" aria-label={label}>
    <table className="office-table">
      <thead><tr>{headers.map(header => <th key={header} scope="col">{header}</th>)}</tr></thead>
      <tbody>{children}</tbody>
    </table>
  </div>
}

export function OfficeRows({ count, children }: { count: number; children: ReactNode }) {
  return count ? children : <Empty>По выбранным фильтрам записей нет.</Empty>
}
