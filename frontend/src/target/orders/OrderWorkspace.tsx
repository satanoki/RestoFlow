import { LayoutGrid, ShoppingBag, WifiOff } from 'lucide-react'
import { useCallback, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Empty, Failure, Loading, Modal, message } from '../../ui'
import { ApiError, CommandOutcomeUnknown, prepareCommand, read } from '../api'
import type { OrderCommandResult, Session } from '../api'
import { usePolling } from '../usePolling'
import { WaiterOrder } from '../waiter/WaiterOrder'
import { Catalog } from './Catalog'
import { FloorMap } from './FloorMap'
import { LineEditor } from './LineEditor'
import { OrderPanel } from './OrderPanel'
import type { OrderAction } from './OrderPanel'
import { lineName, parseMinor, quoteLine } from './model'
import type {
  Bill, CloseResult, FloorTable, Guest, LineInput, MenuCategory, MenuItem, Order, OrderLine,
  OrderState, OrderSummary, PaymentInput, Waiter,
} from './model'
import { PrintDialog, ticketFor } from './Documents'
import type { Printable } from './Documents'
import { Payment } from './Payment'
import { forgetCommand, rememberCommand, restoreCommand } from './commandJournal'
import './order.css'

async function loadPosHall(signal: AbortSignal) {
  const [tables, takeaway] = await Promise.all([
    read<FloorTable[]>('floor/', signal), read<OrderSummary[]>('orders/?channel=TAKEAWAY', signal),
  ])
  return { tables, takeaway }
}
async function loadWaiterHall(signal: AbortSignal) {
  return { tables: await read<FloorTable[]>('floor/', signal), takeaway: [] }
}
const loadMenu = (signal?: AbortSignal) => read<MenuCategory[]>('menu/', signal)
const loadWaiters = (signal: AbortSignal) => read<Waiter[]>('pos/waiters/', signal)

type Command = ReturnType<typeof prepareCommand>
type Receipt = OrderCommandResult & { guest_no?: number; order_state?: OrderState; state?: string; sale?: CloseResult['sale'] }
type Pending = { command: Command; finish?: (result: Receipt) => void; refreshPrice?: () => Promise<void> }
type AdminAction = 'open' | 'move' | 'responsible' | 'discount' | 'cancelOrder' | 'cancelLine' | 'deleteLine'
type Dialog =
  | { kind: 'command'; action: AdminAction; version?: number; table?: FloorTable; line?: OrderLine }
  | { kind: 'line'; item: MenuItem | null; version: number; line?: OrderLine; replacement?: OrderLine }
  | { kind: 'payment'; bill: Bill }
  | { kind: 'print'; content: Printable }

const commandTitles: Record<AdminAction, string> = {
  open: 'Открыть стол', move: 'Перенести заказ', responsible: 'Сменить ответственного', discount: 'Скидка на заказ',
  cancelOrder: 'Отменить заказ', cancelLine: 'Отменить позицию', deleteLine: 'Удалить черновик',
}

function WaiterChoice({ current }: { current?: number | null }) {
  const waiters = usePolling(loadWaiters)
  if (waiters.error) return <Failure text={message(waiters.error)} retry={waiters.refresh} />
  if (!waiters.snapshot) return <Loading />
  const options = waiters.snapshot.value.filter(waiter => waiter.id !== current)
  if (!options.length) return <Empty>Доступных официантов нет.</Empty>
  return <label>Ответственный официант
    <select name="responsible_id" required defaultValue="" disabled={!waiters.fresh}>
      <option value="" disabled>Выберите официанта</option>
      {options.map(waiter => <option value={waiter.id} key={waiter.id}>{waiter.display_name}</option>)}
    </select>
  </label>
}

export function OrderWorkspace({ session, compactFooter = false }: { session: Session; compactFooter?: boolean }) {
  const mobile = session.module === 'Waiter'
  const admin = !mobile && session.role === 'ADMIN'
  const [orderId, setOrderId] = useState<number | null>(null)
  const [chosenGuest, setGuest] = useState<Guest>(1)
  const [mine, setMine] = useState(false)
  const [dialog, setDialog] = useState<Dialog | null>(null)
  const [replacement, setReplacement] = useState<OrderLine | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const working = useRef(false)
  const [pending, setPending] = useState<Pending | null>(() => {
    const command = restoreCommand(sessionStorage, session)
    return command ? { command } : null
  })
  const hall = usePolling(mobile ? loadWaiterHall : loadPosHall)
  const menu = usePolling(loadMenu)
  const loadOrder = useCallback((signal: AbortSignal) =>
    orderId === null ? Promise.resolve(null) : read<Order>(`orders/${orderId}/`, signal), [orderId])
  const details = usePolling(loadOrder)
  const tables = hall.snapshot?.value.tables ?? []
  const categories = menu.snapshot?.value ?? []
  const order = details.snapshot?.value
  const guest = chosenGuest === null || order?.guests.includes(chosenGuest) ? chosenGuest : order?.guests[0] ?? 1
  const available = !busy && !pending
  const canEdit = available && details.fresh && !!order && order.state === 'OPEN'
  const tableName = (id: number | null) => tables.find(table => table.id === id)?.label ?? String(id ?? '')
  const title = order?.channel === 'TAKEAWAY' ? 'Навынос' : `Стол ${tableName(order?.table_id ?? null)}`

  function show(next: Dialog) {
    setError('')
    setDialog(next)
  }

  function closeDialog() {
    if (working.current) return
    setError('')
    setDialog(null)
  }

  function selectOrder(id: number | null) {
    setError('')
    setReplacement(null)
    setGuest(1)
    setOrderId(id)
    if (id === null) hall.refresh()
  }

  async function submit(
    task: Pending, execute: (remember: () => void) => Promise<Receipt>, retrying = false,
  ) {
    if (working.current || (pending && !retrying)) return
    working.current = true
    setBusy(true)
    setError('')
    let recorded = false
    try {
      const result = await execute(() => {
        rememberCommand(sessionStorage, task.command)
        recorded = true
      })
      forgetCommand(sessionStorage, task.command)
      setPending(null)
      setDialog(null)
      if (result.sale) {
        selectOrder(null)
        show({ kind: 'print', content: { kind: 'sale', data: result.sale } })
      } else if (task.command.path === 'orders/') selectOrder(result.order_id)
      else task.finish?.(result)
      hall.refresh()
      if (retrying) details.refresh()
    } catch (failure) {
      setError(message(failure))
      if (failure instanceof CommandOutcomeUnknown) {
        setPending(task)
        setDialog(null)
      } else if (recorded && (!retrying || (failure instanceof ApiError && [400, 404, 409].includes(failure.status) &&
          failure.code !== 'session_context_changed'))) {
        forgetCommand(sessionStorage, task.command)
        setPending(null)
      }
      if (failure instanceof ApiError && failure.status === 409) {
        details.refresh()
        hall.refresh()
        if (failure.code === 'price_changed') {
          menu.refresh()
          await task.refreshPrice?.().catch(problem => setError(message(problem)))
        }
      }
    } finally {
      working.current = false
      setBusy(false)
    }
  }

  function open(body: Record<string, unknown>) {
    const snapshot = hall.snapshot
    if (!snapshot || !hall.fresh || !available) return
    const command = prepareCommand(session, 'orders/', 'POST', body)
    void submit({ command }, remember => hall.execute<Receipt>(snapshot, command, { remember }))
  }

  function orderCommand(
    suffix: `${string}/`, method: 'POST' | 'PATCH' | 'DELETE', body?: Record<string, unknown>,
    expectedVersion?: number, finish?: Pending['finish'], verify?: () => Promise<void>,
  ) {
    const snapshot = details.snapshot
    if (!snapshot || !order || !canEdit) return
    if (expectedVersion !== undefined && expectedVersion !== order.version) {
      setError('Заказ изменился. Откройте действие заново и проверьте данные.')
      return
    }
    const command = prepareCommand(session, `orders/${order.id}/${suffix}`, method, body, {
      snapshot: order, sendVersion: method === 'DELETE' ? 'query' : 'body',
    })
    void submit({ command, finish: result => {
      if (result.order_state === 'CANCELLED' || result.state === 'CANCELLED' && suffix === 'cancel/') selectOrder(null)
      finish?.(result)
    }, refreshPrice: verify }, remember => details.execute<Receipt>(snapshot, command, { remember, verify }))
  }

  function retry() {
    const snapshot = hall.snapshot
    if (!pending || !snapshot || !hall.fresh) return
    const original = pending
    void submit(original, remember => hall.execute<Receipt>(snapshot, original.command, { remember }), true)
  }

  function chooseTable(table: FloorTable) {
    if (table.order) selectOrder(table.order.id)
    else if (admin) show({ kind: 'command', action: 'open', table })
    else open({ table_id: table.id })
  }

  function pick(item: MenuItem) {
    if (!order || !canEdit || order.bill_requested_at || !item.is_orderable) return
    const only = item.variants.length === 1 ? item.variants[0] : undefined
    if (!replacement && only?.is_orderable && !only.modifier_groups.length) {
      orderCommand('lines/', 'POST', { variant_id: only.id, guest_no: guest, quantity: 1,
        expected_unit_minor: only.price_minor })
    } else show({ kind: 'line', item, version: order.version, replacement: replacement ?? undefined })
  }

  async function getBill(print: boolean) {
    if (!order || working.current || pending) return
    working.current = true
    setBusy(true)
    setError('')
    try {
      const bill = await read<Bill>(`orders/${order.id}/bill/`)
      show(print ? { kind: 'print', content: { kind: 'bill', data: bill } } : { kind: 'payment', bill })
    } catch (failure) {
      setError(message(failure))
      details.refresh()
    } finally {
      working.current = false
      setBusy(false)
    }
  }

  function action(intent: OrderAction) {
    if (!order || !available) return
    setError('')
    const version = order.version
    switch (intent.kind) {
      case 'addGuest':
        return orderCommand('guests/', 'POST', undefined, version, result => {
          if (result.guest_no !== undefined) setGuest(result.guest_no)
        })
      case 'removeGuest': return orderCommand(`guests/${intent.guest}/`, 'DELETE')
      case 'moveLine': return orderCommand(`lines/${intent.line.line_no}/`, 'PATCH', { guest_no: intent.guest })
      case 'editLine': {
        const item = categories.flatMap(category => category.items).find(candidate =>
          candidate.variants.some(variant => variant.id === intent.line.variant_id))
        return show({ kind: 'line', item: item ?? null, version, line: intent.line })
      }
      case 'replaceLine': return setReplacement(intent.line)
      case 'send': return orderCommand('batches/', 'POST', {
        line_nos: order.lines.filter(line => line.state === 'DRAFT').map(line => line.line_no),
      })
      case 'release': return orderCommand(`courses/${intent.course}/release/`, 'POST')
      case 'serve': return orderCommand(`lines/${intent.line.line_no}/serve/`, 'POST', {
        target_state: intent.line.state === 'READY' ? 'SERVED' : 'READY',
      })
      case 'bill': return orderCommand('bill/', 'POST')
      case 'cancelBill': return orderCommand('bill/cancel/', 'POST')
      case 'ticket': {
        if (mobile) return
        const ticket = ticketFor(order, intent.batch, title)
        if (ticket) show({ kind: 'print', content: ticket })
        return
      }
      case 'printBill': return void getBill(true)
      case 'pay': return void getBill(false)
      case 'cancelLine':
      case 'deleteLine': return show({ kind: 'command', action: intent.kind, version, line: intent.line })
      default: return show({ kind: 'command', action: intent.kind, version })
    }
  }

  function saveLine(input: LineInput, reason: string) {
    if (dialog?.kind !== 'line') return
    const editor = dialog
    const quoted = quoteLine(editor.item, input, editor.line)
    if (!quoted.valid) return
    const body = { ...input, expected_unit_minor: quoted.unit }

    async function verify() {
      const current = (await loadMenu()).flatMap(category => category.items).find(item =>
        item.variants.some(variant => variant.id === input.variant_id)) ?? null
      const actual = quoteLine(current, input, editor.line)
      if (!actual.valid || actual.prices.some((price, index) => price !== quoted.prices[index])) {
        setDialog({ ...editor, item: current })
        throw new Error(actual.valid ? 'Цена позиции обновилась. Проверьте сумму и подтвердите повторно.'
          : 'Вариант или модификаторы больше недоступны. Проверьте выбор.')
      }
    }

    if (editor.replacement) {
      orderCommand(`lines/${editor.replacement.line_no}/replace/`, 'POST',
        { ...body, guest_no: editor.replacement.guest_no, reason }, editor.version, () => setReplacement(null), verify)
    } else if (editor.line) {
      orderCommand(`lines/${editor.line.line_no}/`, 'PATCH', body, editor.version, undefined, verify)
    } else orderCommand('lines/', 'POST', body, editor.version, undefined, verify)
  }

  function pay(input: PaymentInput) {
    if (dialog?.kind !== 'payment') return
    orderCommand('payment/', 'POST', input, dialog.bill.version)
  }

  function submitDialog(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (dialog?.kind !== 'command') return
    const data = new FormData(event.currentTarget)
    const responsible_id = Number(data.get('responsible_id'))
    const reason = String(data.get('reason') ?? '').trim()
    const { action: operation, line, table, version } = dialog
    if (['open', 'responsible'].includes(operation) && responsible_id <= 0) {
      setError('Выберите действующего официанта.')
      return
    }
    const sentOrder = order?.lines.some(row => row.batch_no !== null)
    if ((operation === 'cancelLine' || operation === 'discount' || operation === 'cancelOrder' && sentOrder) && !reason) {
      setError('Укажите причину.')
      return
    }
    switch (operation) {
      case 'open': if (table) open({ table_id: table.id, responsible_id }); return
      case 'move': return orderCommand('move/', 'POST', { table_id: Number(data.get('table_id')) }, version)
      case 'responsible': return orderCommand('responsible/', 'POST', { responsible_id }, version)
      case 'discount': {
        const discount_bp = parseMinor(String(data.get('discount') ?? ''))
        if (discount_bp === undefined || discount_bp > 10000) {
          setError('Введите скидку от 0 до 100% с точностью до двух знаков.')
          return
        }
        return orderCommand('discount/', 'POST', { discount_bp, reason }, version)
      }
      case 'cancelOrder': return orderCommand('cancel/', 'POST', reason ? { reason } : undefined, version)
      case 'cancelLine': if (line) orderCommand(`lines/${line.line_no}/cancel/`, 'POST', { reason }, version); return
      case 'deleteLine': if (line) orderCommand(`lines/${line.line_no}/`, 'DELETE', undefined, version); return
    }
  }

  const commandDialog = dialog?.kind === 'command' ? dialog : null
  const needsReason = commandDialog?.action === 'discount' || commandDialog?.action === 'cancelLine' ||
    commandDialog?.action === 'cancelOrder' && order?.lines.some(line => line.batch_no !== null)
  const staleDialog = dialog?.kind === 'payment' && dialog.bill.version !== order?.version ||
    dialog?.kind === 'line' && dialog.version !== order?.version ||
    commandDialog?.version !== undefined && commandDialog.version !== order?.version
  const dialogError = staleDialog ? 'Заказ изменился. Закройте действие, чтобы проверить актуальные данные.' : error

  const menuDisabled = !canEdit || !menu.fresh || !!order?.bill_requested_at

  function orderPanel(footerTarget?: HTMLElement | null) {
    return order && <OrderPanel order={order} title={title} activeGuest={guest} selectGuest={setGuest} administrator={admin}
      disabled={!canEdit} back={() => { if (!working.current) selectOrder(null) }} action={action}
      kitchenTickets={!mobile} footerTarget={footerTarget} compactFooter={mobile && compactFooter} />
  }

  return <div className="order-workspace">
    {pending ? <div className="connection recovery" role="status">
      <span>{error || 'Результат операции неизвестен.'}</span>
      <button className="button" type="button" disabled={busy || !hall.fresh} onClick={retry}>Повторить исходную команду</button>
    </div> : !dialog && error && <Failure text={error} />}
    {!pending && (orderId === null ? !!hall.error : !!details.error && !!order) &&
      <div className="connection" role="status"><WifiOff size={17} aria-hidden="true" />
        Данные могли устареть. {message(orderId === null ? hall.error : details.error)}
      </div>}
    {orderId === null ? <div className={mobile ? 'waiter-hall' : 'pos-hall'}>
      <section className="panel hall-region" aria-label="Основной зал">
        <div className="region-head hall-heading">
          <h1><LayoutGrid size={24} aria-hidden="true" />Основной зал</h1>
          {!admin && <div className="guest-buttons" role="group" aria-label="Фильтр столов">
            <button type="button" className="button" aria-pressed={!mine} onClick={() => setMine(false)}>Все столы</button>
            <button type="button" className="button" aria-pressed={mine} onClick={() => setMine(true)}>Мои столы</button>
          </div>}
        </div>
        {hall.snapshot ? <FloorMap tables={!admin && mine ? tables.filter(table => table.order?.responsible_id === session.id) : tables}
          disabled={!hall.fresh || !available} onSelect={chooseTable} /> : !hall.error && <Loading />}
      </section>
      {!mobile && <section className="panel takeaway-region" aria-label="Заказы навынос">
        <div className="region-head"><h2><ShoppingBag size={20} aria-hidden="true" />Навынос</h2>
          <button type="button" className="button primary" disabled={!hall.fresh || !available}
            onClick={() => open({ channel: 'TAKEAWAY' })}>Новый заказ навынос</button>
        </div>
        <div className="region-scroll takeaway-list">
          {hall.snapshot && (hall.snapshot.value.takeaway.length ? hall.snapshot.value.takeaway.map(item =>
            <button type="button" className="button" key={item.id} disabled={!available || !hall.fresh}
              onClick={() => selectOrder(item.id)}>Заказ №{item.id}</button>) : <Empty>Открытых заказов навынос нет.</Empty>)}
        </div>
      </section>}
    </div> : order && mobile ? <WaiterOrder panel={orderPanel}
      categories={categories} loaded={!!menu.snapshot} error={menu.error} refresh={menu.refresh}
      disabled={menuDisabled} select={pick} /> : order ? <div className="pos-layout">
      {orderPanel()}
      <div className="catalog-column">
        {replacement && <div className="connection">
          <span>Выберите замену для «{lineName(replacement)}».</span>
          <button type="button" className="button" onClick={() => setReplacement(null)}>Отмена</button>
        </div>}
        {!!menu.error && <Failure text={message(menu.error)} retry={menu.refresh} />}
        {menu.snapshot ? <Catalog categories={categories} select={pick} disabled={menuDisabled} /> : !menu.error && <Loading />}
      </div>
    </div> : <section className="panel work-panel">
      {details.error ? <Failure text={message(details.error)} retry={details.refresh} /> : <Loading />}
      <button type="button" className="button" onClick={() => selectOrder(null)}>Вернуться к залу</button>
    </section>}
    {dialog?.kind === 'print' && <PrintDialog document={dialog.content} close={closeDialog} />}
    {dialog?.kind === 'payment' && <Payment bill={dialog.bill} busy={busy || staleDialog || !canEdit}
      error={dialogError} close={closeDialog} pay={pay} />}
    {dialog?.kind === 'line' && <LineEditor item={dialog.item} line={dialog.line}
      guest={dialog.line ? dialog.line.guest_no : dialog.replacement ? dialog.replacement.guest_no : guest}
      replacement={!!dialog.replacement} close={closeDialog} save={saveLine} error={dialogError}
      busy={busy || staleDialog || !canEdit} />}
    {commandDialog && <Modal title={commandTitles[commandDialog.action]} close={closeDialog}>
      <form className="pos-form" onSubmit={submitDialog}>
        {commandDialog.table && <p>Стол {commandDialog.table.label}</p>}
        {commandDialog.line && <p>{lineName(commandDialog.line)}</p>}
        {(commandDialog.action === 'open' || commandDialog.action === 'responsible') &&
          <WaiterChoice current={commandDialog.action === 'responsible' ? order?.responsible_id : undefined} />}
        {commandDialog.action === 'move' && <label>Свободный стол
          <select name="table_id" required defaultValue="" disabled={!hall.fresh}>
            <option value="" disabled>Выберите стол</option>
            {tables.filter(table => table.status === 'FREE').map(table => <option value={table.id} key={table.id}>Стол {table.label}</option>)}
          </select>
        </label>}
        {commandDialog.action === 'discount' && <label>Скидка, %
          <input name="discount" inputMode="decimal" defaultValue={String((order?.discount_bp ?? 0) / 100)} required />
        </label>}
        {needsReason && <label>Причина<textarea name="reason" maxLength={500} required /></label>}
        {dialogError && <Failure text={dialogError} />}
        <div className="form-actions"><button type="submit" className="button primary"
          disabled={busy || staleDialog || (commandDialog.action === 'open' ? !hall.fresh : !canEdit)}>
          {commandTitles[commandDialog.action]}
        </button></div>
      </form>
    </Modal>}
  </div>
}
