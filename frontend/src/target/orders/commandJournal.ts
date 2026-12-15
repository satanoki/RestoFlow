import type { prepareCommand, Session } from '../api'

type Command = ReturnType<typeof prepareCommand>
type Owner = Pick<Session, 'id' | 'module'>
const journalKey = ({ id, module }: Owner) => `restoflow.pending.${id}.${module}`

function containsPin(value: unknown): boolean {
  return value !== null && typeof value === 'object' &&
    Object.entries(value).some(([field, entry]) => field.toLowerCase() === 'pin' || containsPin(entry))
}

function isOfficeCommand({ path, method, body }: Command) {
  const allowed =
    (method === 'POST' && (/^menu\/(categories|items|variants|groups|modifiers)\/$/.test(path) ||
      /^menu\/(items|variants|modifiers)\/[1-9]\d*\/availability\/$/.test(path))) ||
    (['PUT', 'DELETE'].includes(method) && /^menu\/(categories|items|variants|groups|modifiers)\/[1-9]\d*\/$/.test(path)) ||
    (method === 'PATCH' && /^employees\/[1-9]\d*\/$/.test(path))
  if (!allowed) return false
  if (method === 'DELETE') return body === undefined
  if (typeof body !== 'string') return false
  const fields: unknown = JSON.parse(body)
  return fields !== null && typeof fields === 'object' && !Array.isArray(fields) && !containsPin(fields)
}

function allowedRoute(owner: Owner, path: string, method: Command['method']) {
  if (owner.module === 'Kitchen') {
    return method === 'POST' && (
      /^orders\/[1-9]\d*\/(lines|batches)\/[1-9]\d*\/ready\/$/.test(path) ||
      /^menu\/(items|variants|modifiers)\/[1-9]\d*\/availability\/$/.test(path)
    )
  }
  return path.startsWith('orders/') && ['POST', 'PATCH', 'DELETE'].includes(method)
}

export function restoreCommand(storage: Storage, owner: Owner): Command | null {
  try {
    const raw = storage.getItem(journalKey(owner))
    if (!raw) return null
    const command: Command = JSON.parse(raw)
    if (command.context?.id !== owner.id || command.context.module !== owner.module ||
        typeof command.path !== 'string' ||
        !(owner.module === 'Office' ? isOfficeCommand(command) : allowedRoute(owner, command.path, command.method)) ||
        !/^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(command.key) ||
        (command.body !== undefined && typeof command.body !== 'string')) return null
    return Object.freeze({ ...command, context: Object.freeze({ id: owner.id, module: owner.module }) })
  } catch {
    return null
  }
}

export function rememberCommand(storage: Storage, command: Command) {
  const key = journalKey(command.context)
  try {
    if (command.context.module === 'Office' && !isOfficeCommand(command)) {
      throw new Error('Команда не поддерживается журналом.')
    }
    const previous = storage.getItem(key)
    const encoded = JSON.stringify(command)
    if (previous !== null && previous !== encoded) {
      throw new Error('В журнале уже есть неподтверждённая команда.')
    }
    storage.setItem(key, encoded)
  } catch {
    throw new Error('Не удалось сохранить команду для безопасного повтора. Команда не отправлена.')
  }
}

export function forgetCommand(storage: Storage, command: Command) {
  if (restoreCommand(storage, command.context)?.key === command.key) {
    storage.removeItem(journalKey(command.context))
  }
}
