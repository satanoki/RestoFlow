import { AlertCircle, ArrowLeft, ChevronDown, Clock3, Plus, Printer, Send, Wallet } from 'lucide-react'
import type { MouseEvent } from 'react'
import { createPortal } from 'react-dom'
import { Empty } from '../../ui'
import { courseNames, guestName, lineName, money, timeLabel } from './model'
import type { Course, Guest, Order, OrderLine } from './model'

export type OrderAction =
  | { kind: 'addGuest' | 'send' | 'bill' | 'cancelBill' | 'printBill' | 'pay' | 'move' |
      'responsible' | 'discount' | 'cancelOrder' }
  | { kind: 'removeGuest'; guest: number }
  | { kind: 'moveLine'; line: OrderLine; guest: Guest }
  | { kind: 'editLine' | 'deleteLine' | 'cancelLine' | 'replaceLine' | 'serve'; line: OrderLine }
  | { kind: 'release'; course: Course }
  | { kind: 'ticket'; batch: number }

const lineStates = {
  DRAFT: 'Черновик', QUEUED: 'Отправлено', READY: 'Готово', SERVED: 'Подано', CANCELLED: 'Отменено',
}

function closeOptionsOnChoice(event: MouseEvent<HTMLDivElement>) {
  if ((event.target as Element).closest('button')) event.currentTarget.closest('details')?.removeAttribute('open')
}

function LineCard({ line, guests, disabled, editable, administrator, action }: {
  line: OrderLine; guests: number[]; disabled: boolean; editable: boolean;
  administrator: boolean; action: (action: OrderAction) => void;
}) {
  const active = line.state !== 'CANCELLED'
  const draft = line.state === 'DRAFT'
  const state = line.state === 'QUEUED' && !line.course_released_at ? 'Ждёт курса' : lineStates[line.state]
  return <article className={`order-line line-${line.state}`}>
    <div className="line-title"><strong>{lineName(line)}</strong><span>×{line.quantity}</span>
      {active && <strong>{money(line.line_total_minor)}</strong>}
    </div>
    <div className="line-meta">
      <span className="line-status">{state}</span>
      {line.course_no > 0 && <span>{courseNames[line.course_no]}</span>}
      {line.sent_at && <span>Отправлено в {timeLabel(line.sent_at)}</span>}
      {line.timer_minutes !== null && <span><Clock3 size={14} aria-hidden="true" />{line.timer_minutes} мин</span>}
    </div>
    {line.modifiers.length > 0 && <p className="line-note">
      {line.modifiers.map(option => `${option.modifier_name}${option.quantity > 1 ? ` ×${option.quantity}` : ''}`)
        .join(', ')}
    </p>}
    {line.comment && <p className="line-note">{line.comment}</p>}
    {active && <div className="line-actions">
      {draft && <button type="button" className="button" disabled={!editable} onClick={() => action({ kind: 'editLine', line })}>
        Изменить
      </button>}
      {line.state === 'READY' && <button type="button" className="button" disabled={disabled}
        onClick={() => action({ kind: 'serve', line })}>Подано</button>}
      <details>
        <summary className="button" aria-label={`Действия: ${line.item_name}`}>Ещё <ChevronDown size={16} aria-hidden="true" /></summary>
          <div className="line-more" onClick={event => {
            if ((event.target as Element).closest('button')) event.currentTarget.closest('details')?.removeAttribute('open')
          }}>
          <label>Перенести позицию
            <select disabled={!editable} value="" aria-label={`Перенести позицию: ${line.item_name}`}
              onChange={event => {
                const value = event.target.value
                if (value) {
                  event.currentTarget.closest('details')?.removeAttribute('open')
                  action({ kind: 'moveLine', line, guest: value === 'shared' ? null : Number(value) })
                }
              }}>
              <option value="">Выбрать секцию</option>
              {[...guests, null].filter(guest => guest !== line.guest_no).map(guest =>
                <option key={guest ?? 'shared'} value={guest ?? 'shared'}>{guestName(guest)}</option>)}
            </select>
          </label>
          {draft && <button type="button" className="button danger" disabled={!editable}
            onClick={() => action({ kind: 'deleteLine', line })}>Удалить черновик</button>}
          {line.state === 'SERVED' && <button type="button" className="button" disabled={disabled}
            onClick={() => action({ kind: 'serve', line })}>Отменить подачу</button>}
          {!draft && administrator && <>
            <button type="button" className="button" disabled={!editable}
              onClick={() => action({ kind: 'replaceLine', line })}>Заменить позицию</button>
            <button type="button" className="button danger" disabled={!editable}
              onClick={() => action({ kind: 'cancelLine', line })}>Отменить позицию</button>
          </>}
        </div>
      </details>
    </div>}
  </article>
}

export function OrderPanel({
  order, title, activeGuest, selectGuest, administrator, disabled, back, action, footerTarget,
  kitchenTickets = true, compactFooter = false,
}: {
  order: Order; title: string; activeGuest: Guest; selectGuest: (guest: Guest) => void;
  administrator: boolean; disabled: boolean; back: () => void; action: (action: OrderAction) => void;
  footerTarget?: HTMLElement | null; kitchenTickets?: boolean; compactFooter?: boolean;
}) {
  const active = order.lines.filter(line => line.state !== 'CANCELLED')
  const drafts = active.filter(line => line.state === 'DRAFT')
  const hasSent = order.lines.some(line => line.batch_no !== null)
  const bill = !!order.bill_requested_at
  const blocked = disabled || order.state !== 'OPEN'
  const editable = !blocked && !bill
  const courses = new Set(active.filter(line => line.state === 'QUEUED' && !line.course_released_at && line.course_no > 0)
    .map(line => line.course_no))
  const batches = kitchenTickets ? [...new Set(order.lines.flatMap(line => line.batch_no === null ? [] : [line.batch_no]))] : []

  const releaseButtons = [...courses].sort().map(course => <button type="button" className="button" disabled={blocked}
    key={course} onClick={() => action({ kind: 'release', course })}>Выпустить {courseNames[course]}</button>)
  const cancelBillButton = bill && <button type="button" className="button" disabled={blocked}
    onClick={() => action({ kind: 'cancelBill' })}>Снять пречек</button>

  const footer = <footer className={compactFooter ? 'order-footer order-footer-compact' : 'order-footer'}
    aria-label="Основные действия заказа">
    {!compactFooter && courses.size > 0 && <div className="course-actions">{releaseButtons}</div>}
    <div className="order-total"><span>Итого</span><strong>{money(order.total_minor)}</strong>
      {order.discount_bp > 0 && <small>Скидка {order.discount_bp / 100}%</small>}
    </div>
    <div className="primary-actions">
      <button type="button" className="button primary" disabled={!editable || !drafts.length} onClick={() => action({ kind: 'send' })}>
        <Send size={17} aria-hidden="true" />Отправить
      </button>
      <button type="button" className="button" disabled={blocked || (!bill && (!!drafts.length || !active.length))}
        onClick={() => action({ kind: bill ? 'printBill' : 'bill' })}>
        <Printer size={17} aria-hidden="true" />{bill ? 'Печать пречека' : 'Пречек'}
      </button>
      <button type="button" className="button" disabled={blocked || !bill || !active.length || active.some(line => line.state !== 'SERVED')}
        onClick={() => action({ kind: 'pay' })}><Wallet size={17} aria-hidden="true" />Оплата</button>
      {!compactFooter ? cancelBillButton : (courses.size > 0 || bill) &&
        <details className="order-options compact-order-options">
          <summary className="button icon-action" aria-label="Дополнительные действия"
            onMouseDown={event => event.preventDefault()}>Ещё</summary>
          <div className="order-options-list panel" onClick={closeOptionsOnChoice}>
            {releaseButtons}
            {cancelBillButton}
          </div>
        </details>}
    </div>
  </footer>

  return <section className="panel order-region" aria-label="Заказ">
    <div className="region-head">
      <div className="order-heading">
        <button type="button" className="button icon-action" onClick={back} aria-label="Вернуться к залу">
          <ArrowLeft size={20} aria-hidden="true" />
        </button>
        <div><h2>{title}</h2><p className="muted">Заказ №{order.id}{order.responsible_name ? ` · ${order.responsible_name}` : ''}</p></div>
        <details className="order-options">
          <summary className="button">Действия <ChevronDown size={16} aria-hidden="true" /></summary>
          <div className="order-options-list panel" onClick={closeOptionsOnChoice}>
            {order.channel === 'DINE_IN' && <button type="button" className="button" disabled={!editable}
              onClick={() => action({ kind: 'move' })}>Перенести заказ</button>}
            {administrator && <>
              {order.channel === 'DINE_IN' && <button type="button" className="button" disabled={!editable}
                onClick={() => action({ kind: 'responsible' })}>Сменить ответственного</button>}
              <button type="button" className="button" disabled={!editable}
                onClick={() => action({ kind: 'discount' })}>Скидка на заказ</button>
            </>}
            {(!hasSent || administrator) && <button type="button" className="button danger" disabled={!editable}
              onClick={() => action({ kind: 'cancelOrder' })}>Отменить заказ</button>}
            {batches.map(batch => <button type="button" className="button" disabled={blocked}
              key={batch} onClick={() => action({ kind: 'ticket', batch })}>
              <Printer size={16} aria-hidden="true" />Тикет партии №{batch}
            </button>)}
          </div>
        </details>
      </div>
      <div className="guest-buttons" role="group" aria-label="Активный гость">
        {[...order.guests, null].map(guest => <button type="button" className="button" key={guest ?? 'shared'}
          aria-pressed={guest === activeGuest} onClick={() => selectGuest(guest)}>{guestName(guest)}</button>)}
        <button type="button" className="button icon-action" disabled={!editable} aria-label="Добавить гостя"
          onClick={() => action({ kind: 'addGuest' })}><Plus size={19} aria-hidden="true" /></button>
      </div>
      {bill && <div className="bill-indicator"><AlertCircle size={16} aria-hidden="true" />Активный пречек</div>}
    </div>
    <div className="region-scroll order-scroll">
      {order.sections.map(section => {
        const lines = order.lines.filter(line => line.guest_no === section.guest_no)
        const nonempty = lines.some(line => line.state !== 'CANCELLED')
        return <section className="guest-section" key={section.guest_no ?? 'shared'} aria-label={guestName(section.guest_no)}>
          <div className="section-heading">
            <h3>{guestName(section.guest_no)}</h3><span>{money(section.subtotal_minor)}</span>
            {section.guest_no !== null && order.guests.length > 1 && !nonempty &&
              <button type="button" className="button" disabled={!editable}
                onClick={() => action({ kind: 'removeGuest', guest: section.guest_no! })}>Удалить гостя</button>}
          </div>
          {lines.length ? lines.map(line => <LineCard key={line.line_no} line={line} guests={order.guests}
            administrator={administrator} editable={editable} disabled={blocked} action={action} />)
            : <Empty>Позиций пока нет.</Empty>}
        </section>
      })}
    </div>
    {footerTarget === undefined ? footer : footerTarget && createPortal(footer, footerTarget)}
  </section>
}
