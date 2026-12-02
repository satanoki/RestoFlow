export type Role = 'admin' | 'waiter' | 'cook'
export type Status = 'new' | 'accepted' | 'cooking' | 'ready' | 'served' | 'completed' | 'cancelled'
export type Payment = 'cash' | 'card'
export type User = { id: number; username: string; name: string; role: Role }
export type Session = { user: User | null; today: string; timezone: string }
export type Employee = { id: number; username: string; first_name: string; last_name: string; role: Role; is_active: boolean }
export type Category = { id: number; name: string }
export type Dish = { id: number; name: string; category: number; price: number; available: boolean }
export type Table = { id: number; number: number; seats: number; active_order: number | null }
export type Order = {
  id: number; table: number | null; table_number: number | null; employee_name: string
  status: Status; comment: string; total: number; version: number; payment: Payment | ''
  paid_at: string | null; created_at: string; completed_at: string | null
  items: { id: number; dish: number; name: string; price: number; quantity: number; comment: string }[]
}
export type OrderList = { count: number; orders: Order[] }
export type Report = {
  revenue: number; sales: number; orders: number; active: number; average: number
  start: string; end: string
  series: { day: string; revenue: number; sales: number }[]
  popular: { dish_id: number; name: string; quantity: number }[]
}

export const roles: Record<Role, string> = { admin: 'Администратор', waiter: 'Официант', cook: 'Повар' }
export const statuses: Record<Status, string> = {
  new: 'Новый', accepted: 'Принят', cooking: 'Готовится', ready: 'Готов', served: 'Выдан',
  completed: 'Завершён', cancelled: 'Отменён',
}
export const payments: Record<Payment, string> = { cash: 'Наличные', card: 'Безналичные' }

const formatter = new Intl.NumberFormat('ru-RU', { style: 'currency', currency: 'RUB', minimumFractionDigits: 0 })
export const money = (minor: number) => formatter.format(minor / 100)
export const localDate = (day: string) => day.split('-').reverse().slice(0, 2).join('.')
export const timestamp = (date: string, timeZone: string) =>
  new Intl.DateTimeFormat('ru-RU', { dateStyle: 'short', timeStyle: 'short', timeZone }).format(new Date(date))

const fieldLabels: Record<string, string> = {
  username: 'Логин', name: 'Название', price: 'Цена', password: 'Пароль', table: 'Стол',
  items: 'Состав заказа', comment: 'Комментарий', start: 'Начало периода', end: 'Конец периода',
}

function errorMessage(value: unknown): string {
  if (typeof value === 'string') return value
  if (Array.isArray(value)) return value.map(errorMessage).filter(Boolean).join(' ')
  if (value && typeof value === 'object') {
    return Object.entries(value).map(([field, detail]) => {
      const label = fieldLabels[field]
      const message = errorMessage(detail)
      return label && message ? label + ' — ' + message : message
    }).filter(Boolean).join(' ')
  }
  return ''
}

export class ApiError extends Error {
  status: number

  constructor(message: string, status: number) {
    super(message)
    this.status = status
  }
}

export async function api<T>(path: string, method = 'GET', body?: unknown, signal?: AbortSignal): Promise<T> {
  const match = document.cookie.match(/(?:^|; )csrftoken=([^;]+)/)
  const headers: Record<string, string> = { Accept: 'application/json' }
  if (method !== 'GET' && match) headers['X-CSRFToken'] = decodeURIComponent(match[1])
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  let response: Response
  try {
    response = await fetch('/api/' + path, { method, headers, credentials: 'same-origin', signal,
      body: body === undefined ? undefined : JSON.stringify(body) })
  } catch (error) {
    if (signal?.aborted) throw error
    throw new Error('Сервер недоступен. Проверьте запуск RestoFlow и повторите попытку.')
  }
  const data = await response.json().catch(() => undefined)
  if (!response.ok || data === undefined) {
    throw new ApiError(errorMessage(data) || 'Сервер не смог обработать запрос. Повторите попытку.', response.status)
  }
  return data as T
}

export function endpoint(path: string, filters: Record<string, string>) {
  const params = new URLSearchParams(Object.entries(filters).filter(([, value]) => value))
  return path + (params.size ? '?' + params : '')
}
