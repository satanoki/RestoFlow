import { useEffect, useRef, useState } from 'react'
import { ApiError, sendCommand } from './api'

type Snapshot<T> = Readonly<{ value: T; receivedAt: number }>
type PollState<T> = {
  snapshot?: Snapshot<T>;
  fresh: boolean;
  error?: unknown;
}

type PollControl<T> = {
  refresh: () => void;
  during: <R>(action: (beforeSend: () => void) => Promise<R>, options?: ActionOptions<T>) => Promise<R>;
}

type ActionOptions<T> = { expected?: Snapshot<T>; clearOnSuccess?: boolean }

export function usePolling<T>(read: (signal: AbortSignal) => Promise<T>, interval = 3000) {
  const [view, setView] = useState<{ read: typeof read; state: PollState<T> }>()
  const control = useRef<PollControl<T>>()

  useEffect(() => {
    let active = true
    let reading: AbortController | undefined
    let writing = false
    let revision = 0
    let state: PollState<T> = { fresh: false }

    function publish(next: PollState<T>) {
      state = next
      if (active) setView({ read, state })
    }

    function cancelRead() {
      reading?.abort()
      reading = undefined
    }

    async function refresh() {
      if (!active || writing || reading || document.hidden || !navigator.onLine) return
      const request = new AbortController()
      reading = request
      try {
        const value = await read(request.signal)
        if (reading === request) publish({ snapshot: { value, receivedAt: Date.now() }, fresh: true })
      } catch (error) {
        if (reading !== request) return
        const inaccessible = error instanceof ApiError && [401, 403, 404].includes(error.status)
        publish({ snapshot: inaccessible ? undefined : state.snapshot, fresh: false, error })
      } finally {
        if (reading === request) reading = undefined
      }
    }

    function suspend() {
      revision += 1
      cancelRead()
      publish({ ...state, fresh: false })
    }

    function onOffline() {
      suspend()
      publish({ ...state, error: new ApiError(0, 'network', 'Нет связи с сервером.') })
    }

    function onVisibilityChange() {
      if (document.hidden) suspend()
      else void refresh()
    }

    async function during<R>(
      action: (beforeSend: () => void) => Promise<R>, { expected, clearOnSuccess }: ActionOptions<T> = {},
    ) {
      if (!active || writing) throw new Error('Дождитесь завершения текущего действия.')
      if (expected && (!state.fresh || state.snapshot !== expected || !navigator.onLine ||
          document.hidden || Date.now() - expected.receivedAt > interval * 2)) {
        void refresh()
        throw new Error('Данные устарели. Дождитесь обновления и проверьте действие.')
      }
      writing = true
      suspend()
      const currentRevision = revision
      try {
        const result = await action(() => {
          if (!active || revision !== currentRevision || !navigator.onLine || document.hidden ||
              (expected && Date.now() - expected.receivedAt > interval * 2)) {
            throw new Error('Данные устарели. Дождитесь обновления и проверьте действие.')
          }
        })
        if (clearOnSuccess) publish({ fresh: false })
        return result
      } finally {
        writing = false
        await refresh()
      }
    }

    control.current = { refresh, during }
    if (navigator.onLine) {
      publish(state)
      void refresh()
    } else onOffline()
    const timer = window.setInterval(refresh, interval)
    window.addEventListener('online', refresh)
    window.addEventListener('offline', onOffline)
    document.addEventListener('visibilitychange', onVisibilityChange)
    return () => {
      active = false
      control.current = undefined
      cancelRead()
      window.clearInterval(timer)
      window.removeEventListener('online', refresh)
      window.removeEventListener('offline', onOffline)
      document.removeEventListener('visibilitychange', onVisibilityChange)
    }
  }, [read, interval])

  function during<R>(action: (beforeSend: () => void) => Promise<R>, options?: ActionOptions<T>): Promise<R> {
    const current = control.current
    if (!current || view?.read !== read) return Promise.reject(new Error('Дождитесь обновления данных.'))
    return current.during(action, options)
  }

  return {
    ...(view?.read === read ? view.state : { fresh: false }),
    refresh: () => control.current?.refresh(),
    during,
    // Keep the prepared command for an explicit retry. The new snapshot only gates the attempt.
    execute: <R,>(snapshot: Snapshot<T>, command: Parameters<typeof sendCommand>[0], checks?: {
      verify?: () => Promise<void>; remember?: () => void;
    }) =>
      during(async beforeSend => {
        await checks?.verify?.()
        return sendCommand<R>(command, () => {
          beforeSend()
          checks?.remember?.()
        })
      }, { expected: snapshot }),
  }
}
