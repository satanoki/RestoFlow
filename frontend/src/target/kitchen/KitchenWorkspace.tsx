import { useRef, useState } from 'react'
import { Ban, ClipboardList } from 'lucide-react'
import { Empty, Failure, Loading, message } from '../../ui'
import { ApiError, CommandOutcomeUnknown, prepareCommand, read } from '../api'
import type { Session } from '../api'
import { forgetCommand, rememberCommand, restoreCommand } from '../orders/commandJournal'
import { usePolling } from '../usePolling'
import { KitchenBatchCard } from './KitchenBatchCard'
import type { KitchenBatch } from './KitchenBatchCard'
import { KitchenStopList } from './KitchenStopList'
import type { KitchenCategory, StopResource } from './KitchenStopList'
import './kitchen.css'

type Command = ReturnType<typeof prepareCommand>
const loadQueue = (signal: AbortSignal) => read<KitchenBatch[]>('kitchen/batches/', signal)
const loadMenu = (signal: AbortSignal) => read<KitchenCategory[]>('menu/', signal)

export function KitchenWorkspace({ session }: { session: Session }) {
  const queue = usePolling(loadQueue)
  const menu = usePolling(loadMenu)
  const [stopList, setStopList] = useState(false)
  const [pending, setPending] = useState(() => restoreCommand(sessionStorage, session))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const running = useRef(false)

  function execute(command: Command, remember: () => void) {
    if (command.path.startsWith('menu/')) {
      return menu.snapshot && menu.execute(menu.snapshot, command, { remember })
    }
    return queue.snapshot && queue.execute(queue.snapshot, command, { remember })
  }

  async function submit(command: Command, retry = false) {
    if (running.current || (pending && !retry)) return
    running.current = true
    setBusy(true)
    setError('')
    let recorded = false
    try {
      const request = execute(command, () => {
        rememberCommand(sessionStorage, command)
        recorded = true
      })
      if (!request) return
      await request
      forgetCommand(sessionStorage, command)
      setPending(null)
    } catch (failure) {
      if (failure instanceof CommandOutcomeUnknown) {
        setPending(command)
      } else {
        setError(message(failure))
        if (recorded && (!retry || (failure instanceof ApiError &&
            [400, 404, 409].includes(failure.status) && failure.code !== 'session_context_changed'))) {
          forgetCommand(sessionStorage, command)
          setPending(null)
        }
      }
    } finally {
      running.current = false
      setBusy(false)
    }
  }

  function ready(batch: KitchenBatch, lineNos: number[], lineNo?: number) {
    const target = lineNo === undefined ? `batches/${batch.batch_no}` : `lines/${lineNo}`
    void submit(prepareCommand(session, `orders/${batch.order_id}/${target}/ready/`, 'POST',
      lineNo === undefined ? { line_nos: lineNos } : undefined, { snapshot: batch, sendVersion: 'body' }))
  }

  function changeAvailability(resource: StopResource, id: number, available: boolean) {
    void submit(prepareCommand(session, `menu/${resource}/${id}/availability/`, 'POST', { is_available: available }))
  }

  const visible = stopList ? menu : queue
  const retryFresh = pending?.path.startsWith('menu/') ? menu.fresh : queue.fresh
  const disabled = busy || !!pending || !visible.fresh
  return <section className="kitchen-workspace" aria-label="Рабочее место кухни">
    <nav className="kitchen-navigation" aria-label="Разделы кухни">
      <button type="button" className="button" aria-pressed={!stopList} onClick={() => setStopList(false)}>
        <ClipboardList size={20} aria-hidden="true" />Очередь
      </button>
      <button type="button" className="button" aria-pressed={stopList} onClick={() => setStopList(true)}>
        <Ban size={20} aria-hidden="true" />Стоп-лист
      </button>
    </nav>
    {pending && <div className="connection kitchen-recovery" role="status">
      <span>Результат команды неизвестен.</span>
      <button type="button" className="button" disabled={busy || !retryFresh}
        onClick={() => void submit(pending, true)}>Повторить исходную команду</button>
    </div>}
    {error && <Failure text={error} />}
    {visible.error ? <Failure text={message(visible.error)} retry={visible.refresh} /> : null}
    {!visible.snapshot && !visible.error && <Loading />}
    {stopList ? menu.snapshot && <KitchenStopList categories={menu.snapshot.value} disabled={disabled}
      change={changeAvailability} /> : queue.snapshot && (queue.snapshot.value.length > 0
      ? <div className="kitchen-grid">
        {queue.snapshot.value.map(batch => <KitchenBatchCard key={`${batch.order_id}:${batch.batch_no}`}
          batch={batch} disabled={disabled} ready={ready} />)}
      </div>
      : <Empty>Нет активных партий.</Empty>)}
  </section>
}
