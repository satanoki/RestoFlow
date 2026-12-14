import type { prepareCommand, Session } from '../api'

type Command = ReturnType<typeof prepareCommand>
type Owner = Pick<Session, 'id' | 'module'>
const journalKey = ({ id, module }: Owner) => `restoflow.pending.${id}.${module}`

export function restoreCommand(storage: Storage, owner: Owner): Command | null {
  try {
    const raw = storage.getItem(journalKey(owner))
    if (!raw) return null
    const command: Command = JSON.parse(raw)
    if (command.context?.id !== owner.id || command.context.module !== owner.module ||
        typeof command.path !== 'string' || !command.path.startsWith('orders/') ||
        !['POST', 'PATCH', 'DELETE'].includes(command.method) ||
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
