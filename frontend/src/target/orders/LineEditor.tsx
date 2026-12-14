import { Minus, Plus } from 'lucide-react'
import { useState } from 'react'
import type { FormEvent } from 'react'
import { Failure, Modal } from '../../ui'
import { courseNames, guestName, lineName, money, quoteLine } from './model'
import type { Course, Guest, LineInput, MenuGroup, MenuItem, OrderLine } from './model'

export function LineEditor({ item, line, guest, replacement, busy, error, close, save }: {
  item: MenuItem | null; line?: OrderLine; guest: Guest; replacement?: boolean;
  busy: boolean; error?: string; close: () => void; save: (line: LineInput, reason: string) => void;
}) {
  const [variantId, setVariantId] = useState(line?.variant_id ??
    (item?.variants.find(variant => variant.is_orderable)?.id ?? 0))
  const [quantity, setQuantity] = useState(String(line?.quantity ?? 1))
  const [comment, setComment] = useState(line?.comment ?? '')
  const [course, setCourse] = useState<Course>(line?.course_no ?? 0)
  const [reason, setReason] = useState('')
  const [selected, setSelected] = useState<Record<number, number>>(
    Object.fromEntries(line?.modifiers.map(option => [option.modifier_id, option.quantity]) ?? []),
  )
  const variant = item?.variants.find(candidate => candidate.id === variantId)
  const groups = variant?.modifier_groups ?? []
  const original = line && line.variant_id === variantId ? line : undefined
  const entries = Object.entries(selected).filter(([, count]) => count > 0)
  const options = groups.flatMap(group => group.options)
  const input = {
    variant_id: variantId, guest_no: guest, quantity: Number(quantity), course_no: course, comment,
    modifiers: entries.map(([id, amount]) => ({ id: Number(id), quantity: amount })),
  }
  const price = quoteLine(item, input, line)
  const valid = price.valid && (!replacement || reason.trim().length > 0)

  function chooseVariant(id: number) {
    setVariantId(id)
    setSelected(id === line?.variant_id ?
      Object.fromEntries(line.modifiers.map(option => [option.modifier_id, option.quantity])) : {})
  }

  function changeOption(group: MenuGroup, id: number, value: number) {
    setSelected(previous => {
      const next = { ...previous }
      if (value > 0 && group.max_choices === 1 && !next[id]) {
        group.options.forEach(option => { delete next[option.id] })
      }
      if (value > 0) next[id] = value
      else delete next[id]
      return next
    })
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    if (!valid || busy) return
    save(input, reason.trim())
  }

  return <Modal title={item?.name ?? (line ? lineName(line) : 'Позиция')} close={close} wide>
    <form className="pos-form" onSubmit={submit}>
      <p className="muted">{replacement ? 'Замена отправленной позиции' : guestName(guest)}</p>
      {(!!item?.variants.length || !!original && !variant) && <fieldset>
        <legend>Вариант</legend>
        <div className="option-grid">{item?.variants.map(option =>
          <button type="button" className="button" key={option.id} aria-pressed={option.id === variantId}
            disabled={busy || (!option.is_orderable && option.id !== line?.variant_id)}
            onClick={() => chooseVariant(option.id)}>
            {option.name || item.name} · {money(line?.variant_id === option.id ? line.base_price_minor : option.price_minor)}
            {!option.is_orderable && <span className="stop-tag">Стоп</span>}
          </button>)}
          {original && !variant && <button type="button" className="button" aria-pressed="true" disabled>
            {original.variant_name || original.item_name} · сохранённый вариант
          </button>}
        </div>
      </fieldset>}
      {groups.map(group => <fieldset key={group.id}>
        <legend>{group.name} <span className="muted">· {group.min_choices ? `От ${group.min_choices} до ${group.max_choices}` :
          `До ${group.max_choices}`}</span></legend>
        {group.options.map(option => {
          const chosen = selected[option.id] ?? 0
          const full = group.max_choices !== 1 && group.options.filter(value => selected[value.id] > 0).length >= group.max_choices
          return <div key={option.id} className="modifier-option">
            <span>{option.name}
              {option.extra_minor !== 0 && <small>{money(original?.modifiers.find(mod => mod.modifier_id === option.id)?.extra_minor
                ?? option.extra_minor)}</small>}
              {!option.is_available && <small className="stop-tag">Стоп</small>}
            </span>
            <button type="button" className="button icon-action" disabled={busy || chosen === 0}
              aria-label={`Уменьшить: ${option.name}`} onClick={() => changeOption(group, option.id, chosen - 1)}>
              <Minus size={17} aria-hidden="true" />
            </button>
            <output aria-label={`Количество: ${option.name}`}>{chosen}</output>
            <button type="button" className="button icon-action"
              disabled={busy || !option.is_available || chosen >= option.max_quantity || (!chosen && full) || !group.max_choices}
              aria-label={`Добавить: ${option.name}`} onClick={() => changeOption(group, option.id, chosen + 1)}>
              <Plus size={17} aria-hidden="true" />
            </button>
          </div>
        })}
      </fieldset>)}
      {original && original.modifiers.some(modifier => !options.some(option => option.id === modifier.modifier_id)) &&
        <p className="muted">Сохранённые добавки: {original.modifiers.filter(modifier =>
          !options.some(option => option.id === modifier.modifier_id)).map(modifier => modifier.modifier_name).join(', ')}</p>}
      <div className="form-pair">
        <label>Количество
          <input type="number" min={1} max={2147483647} step={1} value={quantity}
            onChange={event => setQuantity(event.target.value)} />
        </label>
        <label>Курс<select value={course} onChange={event => setCourse(Number(event.target.value) as Course)}>
          {courseNames.map((name, index) => <option value={index} key={name}>{name}</option>)}
        </select></label>
      </div>
      <label>Комментарий кухне<textarea maxLength={500} value={comment} onChange={event => setComment(event.target.value)} /></label>
      {replacement && <label>Причина замены<textarea required maxLength={500} value={reason}
        onChange={event => setReason(event.target.value)} /></label>}
      {error && <Failure text={error} />}
      <div className="form-actions"><strong>{money(price.total)}</strong>
        <button type="submit" className="button primary" disabled={!valid || busy}>
          {replacement ? 'Заменить' : line ? 'Сохранить' : 'Добавить в заказ'}
        </button>
      </div>
    </form>
  </Modal>
}
