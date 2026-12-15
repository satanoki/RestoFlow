import { useState } from 'react'
import { Printer } from 'lucide-react'
import { Failure, Modal, message } from '../../ui'
import { ApiError, auth, read } from '../api'
import type { Session } from '../api'
import { PrintDialog, paymentNames } from '../orders/Documents'
import { guestName, lineName, money } from '../orders/model'
import type { Order, OrderLine, OrderSummary, Sale } from '../orders/model'
import { confirmOfficeSale } from './model'
import { DateFields, IdField, OfficeFilters, OfficeResult, OfficeRows, OfficeTable, percentLabel, timeLabel,
  useOfficeData } from './officeUI'

type HistoryStatus = { state: 'CLOSED' | 'CANCELLED'; closed_at: string | null; cancelled_at: string | null }
type HistoryRow = OrderSummary & HistoryStatus & { closed_total_minor: number | null }
type HistoryDetail = Order & HistoryStatus & { payment: Sale['payment'] }
const historyStatus = { CLOSED: 'Закрыт', CANCELLED: 'Отменён' }
const lineStatus: Record<OrderLine['state'], string> = {
  DRAFT: 'Черновик', QUEUED: 'Отправлена', READY: 'Готова', SERVED: 'Подана', CANCELLED: 'Отменена',
}
const destination = (order: OrderSummary) => order.channel === 'TAKEAWAY' ? 'Навынос' : `Стол · ID ${order.table_id}`
const eventTime = (order: HistoryStatus) => {
  const timestamp = order.closed_at ?? order.cancelled_at
  return timestamp ? timeLabel(timestamp) : '—'
}

function OrderDetail({ id, close, session }: { id: number; close: () => void; session: Session }) {
  const detail = useOfficeData<HistoryDetail>(`history/${id}/`)
  const [receipt, setReceipt] = useState<Sale>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function preview() {
    if (busy) return
    setBusy(true)
    setError('')
    try {
      setReceipt(await read<Sale>(`orders/${id}/sale/`))
    } catch (failure) {
      setError(message(failure))
    } finally {
      setBusy(false)
    }
  }

  async function reloadSale(orderId: number, signal: AbortSignal) {
    const sale = await confirmOfficeSale(session.id,
      () => read<Sale>(`orders/${orderId}/sale/`, signal), () => auth.me(signal))
    if (!sale) throw new ApiError(403, 'session_context_changed', 'Рабочая сессия изменилась.')
    return sale
  }

  if (receipt) return <PrintDialog document={{ kind: 'sale', data: receipt }} reloadSale={reloadSale}
    close={() => setReceipt(undefined)} />
  return <Modal title={`Заказ №${id}`} close={close} wide>
    <OfficeResult result={detail}>{order => <>
      <dl className="office-meta">
        <div><dt>Статус</dt><dd>{historyStatus[order.state]}</dd></div>
        <div><dt>Дата и время (МСК)</dt><dd>{eventTime(order)}</dd></div>
        <div><dt>Канал</dt><dd>{destination(order)}</dd></div>
        <div><dt>Ответственный</dt><dd>{order.responsible_name ?? '—'}</dd></div>
        <div><dt>Гости</dt><dd>{order.guests.length}</dd></div>
        <div><dt>Оплата</dt><dd>{order.payment ? paymentNames[order.payment.method] : '—'}</dd></div>
      </dl>
      <OfficeRows count={order.lines.length}>
        <OfficeTable label="Состав заказа" headers={['Позиция', 'Кол-во', 'Гость', 'Статус', 'Сумма']}>
          {order.lines.map(line => <tr key={line.line_no}>
            <td><strong>{lineName(line)}</strong>
              {line.modifiers.map(option => <small key={option.modifier_id}>
                {option.modifier_name} ×{option.quantity}
              </small>)}
              {line.comment && <small>{line.comment}</small>}
            </td>
            <td>{line.quantity}</td><td>{guestName(line.guest_no)}</td>
            <td>{lineStatus[line.state]}</td><td>{money(line.line_total_minor)}</td>
          </tr>)}
        </OfficeTable>
      </OfficeRows>
      <dl className="office-meta office-detail-totals">
        <div><dt>До скидки</dt><dd>{money(order.subtotal_minor)}</dd></div>
        <div><dt>Скидка</dt><dd>{percentLabel(order.discount_bp)}</dd></div>
        <div><dt>Итого</dt><dd>{money(order.total_minor)}</dd></div>
        {order.payment && <>
          <div><dt>Наличными</dt><dd>{money(order.payment.cash_minor)}</dd></div>
          <div><dt>Картой</dt><dd>{money(order.payment.card_minor)}</dd></div>
        </>}
      </dl>
      {error && <Failure text={error} />}
      {order.state === 'CLOSED' && <button className="button primary" type="button" disabled={busy || !detail.fresh}
        onClick={() => void preview()}>
        <Printer size={18} aria-hidden="true" />{busy ? 'Загрузка чека…' : 'Итоговый чек'}
      </button>}
    </>}</OfficeResult>
  </Modal>
}

export function OrderHistory({ session }: { session: Session }) {
  const [query, setQuery] = useState('')
  const [selected, setSelected] = useState<number>()
  const result = useOfficeData<HistoryRow[]>('history/', query)
  return <>
    <OfficeFilters apply={next => next === query ? result.refresh() : setQuery(next)}>
      <IdField name="order_id" label="Номер заказа" />
      <IdField name="table_id" label="ID стола" />
      <IdField name="responsible_id" label="ID ответственного" />
      <label>Статус<select name="state">
        <option value="">Все</option><option value="CLOSED">Закрытые</option><option value="CANCELLED">Отменённые</option>
      </select></label>
      <DateFields />
    </OfficeFilters>
    <div className="panel office-card">
      <OfficeResult result={result}>{rows => <OfficeRows count={rows.length}>
        <OfficeTable label="История заказов" headers={['Заказ', 'Статус', 'Канал', 'Ответственный', 'Дата и время (МСК)', 'Итог']}>
          {rows.map(order => <tr key={order.id}>
            <td><button className="office-table-link" type="button" onClick={() => setSelected(order.id)}>
              №{order.id}
            </button></td>
            <td>{historyStatus[order.state]}</td><td>{destination(order)}</td><td>{order.responsible_name ?? '—'}</td>
            <td>{eventTime(order)}</td><td>{order.closed_total_minor === null ? '—' : money(order.closed_total_minor)}</td>
          </tr>)}
        </OfficeTable>
      </OfficeRows>}</OfficeResult>
    </div>
    {selected !== undefined && <OrderDetail key={selected} id={selected} session={session} close={() => setSelected(undefined)} />}
  </>
}
