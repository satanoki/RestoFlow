import { Check, CheckCheck, Clock3, Hourglass, ShoppingBag, UtensilsCrossed } from 'lucide-react'

export type KitchenLine = {
  line_no: number
  item_name: string
  variant_name: string
  quantity: number
  state: 'QUEUED' | 'READY' | 'SERVED' | 'CANCELLED'
  course_no: number
  course_released_at: string | null
  comment: string
  timer_minutes: number | null
  modifiers: { modifier_id: number; group_name: string; modifier_name: string; quantity: number }[]
}

export type KitchenBatch = {
  order_id: number
  batch_no: number
  version: number
  channel: 'DINE_IN' | 'TAKEAWAY'
  table_label: string | null
  responsible_name: string | null
  sent_at: string
  lines: KitchenLine[]
}

const sentTime = new Intl.DateTimeFormat('ru-RU', { hour: '2-digit', minute: '2-digit' })
const lineStatus = { READY: 'Готово', SERVED: 'Подано', CANCELLED: 'Отменено' }

export function KitchenBatchCard({ batch, disabled, ready }: {
  batch: KitchenBatch
  disabled: boolean
  ready: (batch: KitchenBatch, lineNos: number[], lineNo?: number) => void
}) {
  const available = batch.lines.filter(line => line.state === 'QUEUED' && line.course_released_at !== null)
  const takeaway = batch.channel === 'TAKEAWAY'
  const Icon = takeaway ? ShoppingBag : UtensilsCrossed

  return <article className="panel kitchen-batch" aria-label={`Заказ №${batch.order_id}, партия ${batch.batch_no}`}>
    <header className="kitchen-batch-header">
      <h2><Icon size={21} aria-hidden="true" />{takeaway ? `Навынос №${batch.order_id}` : `Стол ${batch.table_label}`}</h2>
      <div className="kitchen-batch-meta">
        <span>Партия {batch.batch_no}</span>
        <time dateTime={batch.sent_at} title="Время отправки">{sentTime.format(new Date(batch.sent_at))}</time>
      </div>
      <p>{batch.responsible_name ?? 'Ответственный не указан'}</p>
    </header>
    <ul className="kitchen-lines">
      {batch.lines.map(line => {
        const queued = line.state === 'QUEUED'
        const waiting = queued && line.course_released_at === null
        return <li key={line.line_no} className={waiting ? 'kitchen-line kitchen-line-waiting' : 'kitchen-line'}>
          <div className="kitchen-line-heading">
            <span className="kitchen-quantity" aria-label={`Количество: ${line.quantity}`}>{line.quantity}×</span>
            <h3>{line.item_name}</h3>
            {line.timer_minutes !== null && <span className="kitchen-timer" title="Минуты с отправки">
              <Clock3 size={16} aria-hidden="true" />{line.timer_minutes} мин
            </span>}
          </div>
          <div className="kitchen-line-details">
            <p className="kitchen-variant">{line.variant_name}{line.course_no > 0 && ` · Курс ${line.course_no}`}</p>
            {line.modifiers.length > 0 && <ul className="kitchen-modifiers">
              {line.modifiers.map(option => <li key={option.modifier_id}>
                {option.group_name}: <strong>{option.modifier_name} ×{option.quantity}</strong>
              </li>)}
            </ul>}
            {line.comment && <p className="kitchen-comment">{line.comment}</p>}
            {waiting && <span className="kitchen-waiting"><Hourglass size={16} aria-hidden="true" />Ждёт курса</span>}
            {line.state !== 'QUEUED' && <span className="kitchen-line-status">{lineStatus[line.state]}</span>}
            {queued && !waiting && <button type="button" className="button kitchen-line-ready" disabled={disabled}
              onClick={() => ready(batch, [], line.line_no)} aria-label={`Готово: ${line.item_name}`}>
              <Check size={18} aria-hidden="true" />Готово
            </button>}
          </div>
        </li>
      })}
    </ul>
    <footer>
      <button type="button" className="button primary" disabled={disabled || available.length === 0}
        onClick={() => ready(batch, available.map(line => line.line_no))}>
        <CheckCheck size={20} aria-hidden="true" />Всё готово
      </button>
    </footer>
  </article>
}
