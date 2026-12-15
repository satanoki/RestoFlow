import { useRef, useState } from 'react'
import { Failure, message } from '../../ui'
import { ApiError, CommandOutcomeUnknown, prepareCommand } from '../api'
import type { Session } from '../api'
import { forgetCommand, rememberCommand, restoreCommand } from '../orders/commandJournal'
import type { useOfficeData } from './officeUI'

type Command = ReturnType<typeof prepareCommand>
type Execute = (command: Command, remember: () => void) => Promise<unknown>
const isPinCommand = (command: Command) => command.method === 'POST' && command.path.startsWith('employees/')
const pinReviewKey = (session: Session) => `restoflow.office.pin-review.${session.id}`

function validationMessages(value: unknown): string[] {
  if (typeof value === 'string') return [value]
  return value !== null && typeof value === 'object' ? Object.values(value).flatMap(validationMessages) : []
}

function commandError(error: unknown, pin: boolean) {
  const details = error instanceof ApiError && error.status === 400 && !pin && error.fields
    ? validationMessages(error.fields).join(' ')
    : ''
  return details || message(error)
}

export function useOfficeCommands(session: Session) {
  const [pending, setPending] = useState(() => restoreCommand(sessionStorage, session))
  const [pinReview, setPinReview] = useState(() => sessionStorage.getItem(pinReviewKey(session)) === '1')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const running = useRef(false)

  function acknowledgePinReview() {
    sessionStorage.removeItem(pinReviewKey(session))
    setPinReview(false)
  }

  async function submit(command: Command, execute: Execute, retry = false) {
    const pin = isPinCommand(command)
    if (running.current || (!retry && (pending || (pin && pinReview)))) return 'failed'
    running.current = true
    setBusy(true)
    setError('')
    let sent = false
    try {
      await execute(command, () => {
        if (pin) sessionStorage.setItem(pinReviewKey(session), '1')
        else rememberCommand(sessionStorage, command)
        sent = true
      })
      if (pin) acknowledgePinReview()
      else forgetCommand(sessionStorage, command)
      setPending(null)
      return 'done'
    } catch (failure) {
      if (failure instanceof CommandOutcomeUnknown) {
        setPending(command)
        return 'unknown'
      }
      setError(commandError(failure, pin))
      if (sent && (!retry || (failure instanceof ApiError &&
          [400, 404, 409].includes(failure.status) && failure.code !== 'session_context_changed'))) {
        if (pin) acknowledgePinReview()
        else forgetCommand(sessionStorage, command)
        setPending(null)
      }
      return 'failed'
    } finally {
      running.current = false
      setBusy(false)
    }
  }

  return { session, pending, busy, error, pinReview, acknowledgePinReview, submit, clearError: () => setError('') }
}

export type OfficeCommands = ReturnType<typeof useOfficeCommands>

export function useManagementActions<T>(
  commands: OfficeCommands, result: ReturnType<typeof useOfficeData<T>>, employee = false,
) {
  const { pending, busy, submit, session } = commands
  const pendingHere = pending && pending.path.startsWith('employees/') === employee ? pending : null
  const snapshot = result.snapshot
  const disabled = busy || !!pending || !result.fresh

  function execute(command: Command, remember: () => void) {
    if (!snapshot) return Promise.reject(new Error('Дождитесь обновления данных.'))
    return result.execute(snapshot, command, { remember })
  }

  return {
    disabled,
    submit: (path: `${string}/`, method: Command['method'], fields?: Record<string, unknown>) =>
      submit(prepareCommand(session, path, method, fields), execute),
    feedback: pendingHere ? <div className="connection office-recovery" role="status">
      <span>{isPinCommand(pendingHere)
        ? 'Результат операции с PIN неизвестен. Исходная команда доступна до закрытия страницы.'
        : 'Результат команды неизвестен.'}</span>
      <button type="button" className="button" disabled={busy || !result.fresh}
        onClick={() => void submit(pendingHere, execute, true)}>Повторить исходную команду</button>
    </div> : null,
  }
}

export function ManagementError({ error }: { error: string }) {
  return error ? <Failure text={error} /> : null
}
