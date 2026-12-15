import { Printer } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { createPortal, flushSync } from 'react-dom'
import { Failure, Modal } from '../../ui'
import { ApiError, read } from '../api'
import { courseNames, guestName, lineName, timeLabel, money, verifyBillForPrint } from './model'
import type { Bill, Order, OrderLine, PaymentMethod, Sale } from './model'

export const paymentNames: Record<PaymentMethod, string> = {
  CASH: 'Наличными', CASHLESS: 'Картой', MIXED: 'Смешанная',
}

type GuestDocument = { kind: 'bill'; data: Bill } | { kind: 'sale'; data: Sale }
type TicketLine = Pick<OrderLine, 'item_name' | 'variant_name' | 'course_no' | 'comment' | 'quantity'> & {
  modifiers: { modifier_name: string; quantity: number }[];
}
type Ticket = {
  kind: 'ticket'; orderId: number; batch: number; table: string;
  responsible: string | null; sentAt: string; lines: TicketLine[];
}
export type Printable = GuestDocument | Ticket

export function ticketFor(order: Order, batch: number, table: string, lineNos?: number[]): Ticket | undefined {
  const rows = order.lines.filter(line => line.batch_no === batch && (!lineNos || lineNos.includes(line.line_no)))
  const sentAt = rows[0]?.sent_at
  if (!sentAt) return undefined
  return {
    kind: 'ticket', orderId: order.id, batch, table, responsible: order.responsible_name, sentAt,
    lines: [...rows].sort((a, b) => a.course_no - b.course_no || a.line_no - b.line_no).map(line => ({
      item_name: line.item_name, variant_name: line.variant_name, course_no: line.course_no,
      comment: line.comment, quantity: line.quantity,
      modifiers: line.modifiers.map(({ modifier_name, quantity }) => ({ modifier_name, quantity })),
    })),
  }
}

function GuestReceipt({ document }: { document: GuestDocument }) {
  const bill = document.data
  const sale = document.kind === 'sale' ? document.data : undefined
  return <>
    <header>
      <h2>{sale ? 'Итоговый чек' : 'Пречек'}</h2>
      <p>Заказ №{bill.order_id}</p>
      {bill.responsible_name && <p>Официант: {bill.responsible_name}</p>}
      {sale && <p>{new Date(sale.closed_at).toLocaleString('ru-RU', { timeZone: 'Europe/Moscow' })}</p>}
    </header>
    {bill.sections.filter(section => section.lines.length > 0).map(section =>
      <section key={section.guest_no ?? 'shared'} className="receipt-section">
        <h3>{guestName(section.guest_no)} <span>{money(section.subtotal_minor)}</span></h3>
        {section.lines.map((line, index) => <div key={index} className="receipt-row">
          <div><strong>{lineName(line)}</strong> ×{line.quantity}
            {line.modifiers.map((modifier, number) => <small key={number}>
              {modifier.modifier_name} ×{modifier.quantity} · {money(modifier.extra_minor)}
            </small>)}
          </div>
          <span>{money(line.line_total_minor)}</span>
        </div>)}
      </section>)}
    <footer>
      {bill.discount_bp > 0 && <p>Сумма до скидки {money(bill.subtotal_minor)} · скидка {bill.discount_bp / 100}%</p>}
      <strong>Итого {money(bill.total_minor)}</strong>
      {sale && (sale.payment ? <div>
        <p>Оплата: {paymentNames[sale.payment.method]}</p>
        {sale.payment.cash_minor > 0 && <p>Наличными {money(sale.payment.cash_minor)} · получено {money(sale.payment.cash_received_minor)}
          {' · '}сдача {money(sale.payment.change_minor)}</p>}
        {sale.payment.card_minor > 0 && <p>Картой {money(sale.payment.card_minor)}</p>}
      </div> : <p>Закрыто с нулевой суммой</p>)}
    </footer>
  </>
}

function KitchenTicket({ ticket }: { ticket: Ticket }) {
  return <>
    <header><h2>Кухонный тикет</h2>
      <p>{ticket.table} · заказ №{ticket.orderId} · партия №{ticket.batch}</p>
      <p>{timeLabel(ticket.sentAt)}{ticket.responsible ? ` · ${ticket.responsible}` : ''}</p>
    </header>
    <section className="receipt-section">
      {ticket.lines.map((line, index) => <div className="receipt-row" key={index}>
        <div><strong>{lineName(line)} ×{line.quantity}</strong>
          <small>{courseNames[line.course_no]}</small>
          {line.modifiers.map((modifier, number) => <small key={number}>{modifier.modifier_name} ×{modifier.quantity}</small>)}
          {line.comment && <small>{line.comment}</small>}
        </div>
      </div>)}
    </section>
  </>
}

export function PrintDialog({ document: content, close, reloadSale }: {
  document: Printable
  close: () => void
  reloadSale?: (orderId: number, signal: AbortSignal) => Promise<Sale>
}) {
  const request = useRef<AbortController>()
  const [busy, setBusy] = useState(false)
  const [approved, setApproved] = useState<true | Sale>()
  const [error, setError] = useState('')
  useEffect(() => () => request.current?.abort(), [])
  const title = content.kind === 'ticket' ? 'Партия на кухню' : content.kind === 'sale' ? 'Заказ закрыт' : 'Печать пречека'
  const receipt = content.kind === 'ticket' ? <KitchenTicket ticket={content} /> : <GuestReceipt document={content} />
  const checkSale = content.kind === 'sale' && !!reloadSale
  const requiresApproval = content.kind === 'bill' || checkSale
  const printable = approved && approved !== true ? <GuestReceipt document={{ kind: 'sale', data: approved }} /> : receipt

  async function print() {
    if (!requiresApproval) {
      window.print()
      return
    }
    if (request.current) return
    const controller = new AbortController()
    request.current = controller
    setBusy(true)
    setError('')
    try {
      if (content.kind === 'sale' && reloadSale) {
        const sale = await reloadSale(content.data.order_id, controller.signal)
        if (controller.signal.aborted) return
        if (sale.order_id !== content.data.order_id) {
          setError('Получен чек другого заказа. Печать заблокирована.')
          return
        }
        flushSync(() => setApproved(sale))
      } else if (content.kind === 'bill') {
        const current = await verifyBillForPrint(content.data,
          () => read<Bill>(`orders/${content.data.order_id}/bill/`, controller.signal))
        if (controller.signal.aborted) return
        if (!current) {
          setError('Пречек изменился. Откройте актуальный пречек для печати.')
          return
        }
        flushSync(() => setApproved(true))
      }
      window.print()
    } catch (failure) {
      if (controller.signal.aborted) return
      if (checkSale) {
        setError(failure instanceof ApiError && [401, 403, 404].includes(failure.status)
          ? 'Нет доступа к итоговому чеку. Печать заблокирована.'
          : 'Не удалось проверить итоговый чек. Проверьте подключение и повторите попытку.')
      } else {
        setError(failure instanceof ApiError && [404, 409].includes(failure.status)
          ? 'Пречек отозван или заказ закрыт. Печать заблокирована.'
          : 'Не удалось проверить пречек. Проверьте подключение и повторите попытку.')
      }
    } finally {
      request.current = undefined
      if (!controller.signal.aborted) {
        setApproved(undefined)
        setBusy(false)
      }
    }
  }

  return <Modal title={title} close={close} wide>
    <article className="receipt preview-receipt">{receipt}</article>
    {error && <Failure text={error} />}
    <div className="form-actions"><button type="button" className="button primary" disabled={busy} onClick={() => void print()}>
      <Printer size={18} aria-hidden="true" />Печать
    </button></div>
    {(!requiresApproval || approved) && createPortal(<article className="receipt print-receipt">{printable}</article>, document.body)}
  </Modal>
}
