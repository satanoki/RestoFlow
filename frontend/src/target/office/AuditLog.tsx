import { useState } from 'react'
import { Modal } from '../../ui'
import { money } from '../orders/model'
import { DateFields, IdField, OfficeFilters, OfficeResult, OfficeRows, OfficeTable, percentLabel, timeLabel,
  useOfficeData } from './officeUI'

type AuditValue = null | boolean | number | string | AuditValue[] | AuditState
type AuditState = { [field: string]: AuditValue }
type AuditEvent = {
  id: number; occurred_at: string; actor_id: number; actor_name: string; order_id: number | null
  action: string; subject_type: string; subject_ref: string; reason: string | null
  before_state: AuditState | null; after_state: AuditState | null
}

const subjects: Record<string, string> = {
  order: 'Заказ', line: 'Позиция', batch: 'Партия', guest: 'Гость', course: 'Курс', employee: 'Сотрудник',
  menu_category: 'Категория', menu_item: 'Блюдо', menu_variant: 'Вариант',
  item_modifier_group: 'Группа модификаторов', item_modifier: 'Модификатор',
}
const menuSubjects = ['menu_category', 'menu_item', 'menu_variant', 'item_modifier_group', 'item_modifier']
const menuActions = { CREATE: 'Создание', UPDATE: 'Редактирование', ARCHIVE: 'Архивирование' }
const actions: Record<string, string> = {
  ORDER_OPENED: 'Открытие заказа', ORDER_CLOSED: 'Закрытие заказа', ORDER_CANCELLED: 'Отмена заказа',
  ORDER_MOVED: 'Перенос заказа', RESPONSIBLE_CHANGED: 'Смена ответственного', DISCOUNT_CHANGED: 'Изменение скидки',
  BILL_REQUESTED: 'Формирование пречека', BILL_CANCELLED: 'Снятие пречека',
  GUEST_ADDED: 'Добавление гостя', GUEST_REMOVED: 'Удаление гостя',
  LINE_ADDED: 'Добавление позиции', LINE_UPDATED: 'Изменение позиции', LINE_MERGED: 'Объединение позиций',
  LINE_REPLACED: 'Замена позиции', LINE_CANCELLED: 'Отмена позиции', LINE_SERVED: 'Подача позиции',
  SERVE_CORRECTED: 'Исправление подачи', LINE_READY: 'Готовность позиции', BATCH_READY: 'Готовность партии',
  BATCH_SENT: 'Отправка партии', COURSE_RELEASED: 'Выпуск курса',
  EMPLOYEE_CREATED: 'Создание сотрудника', EMPLOYEE_UPDATED: 'Изменение сотрудника',
  EMPLOYEE_PIN_RESET: 'Сброс PIN', MENU_ITEM_AVAILABILITY: 'Стоп-лист · блюдо',
  MENU_VARIANT_AVAILABILITY: 'Стоп-лист · вариант', ITEM_MODIFIER_AVAILABILITY: 'Стоп-лист · модификатор',
  ...Object.fromEntries(menuSubjects.flatMap(subject => Object.entries(menuActions).map(([code, label]) =>
    [`${subject.toUpperCase()}_${code}`, `${label} · ${subjects[subject].toLowerCase()}`]))),
}
const fields: Record<string, string> = {
  id: 'ID', version: 'Версия', state: 'Статус', order_state: 'Статус заказа', line_state: 'Статус позиции',
  table_id: 'ID стола', responsible_id: 'ID ответственного', responsible_name: 'Ответственный', discount_bp: 'Скидка',
  guest_no: 'Гость', line_no: 'Номер позиции', variant_id: 'ID варианта', quantity: 'Количество', course_no: 'Курс',
  batch_no: 'Номер партии', total_minor: 'Сумма', change_minor: 'Сдача', bill_requested_at: 'Время пречека',
  name: 'Название', category_id: 'ID категории', item_id: 'ID блюда', group_id: 'ID группы',
  price_minor: 'Цена', extra_minor: 'Доплата', base_price_minor: 'Цена позиции', sort_order: 'Порядок',
  min_choices: 'Минимум вариантов', max_choices: 'Максимум вариантов', max_quantity: 'Максимум порций',
  is_available: 'Доступность', archived_at: 'Архивировано', display_name: 'Имя', role: 'Роль', is_active: 'Активность',
  variant: 'Вариант', options: 'Модификаторы', line_nos: 'Номера позиций', line: 'Позиция',
  result_line: 'Итоговая позиция', modifiers: 'Модификаторы', modifier_id: 'ID модификатора',
}
const names: Record<string, string> = {
  OPEN: 'Открыт', CLOSED: 'Закрыт', CANCELLED: 'Отменён', DRAFT: 'Черновик', QUEUED: 'Отправлено',
  READY: 'Готово', SERVED: 'Подано', ADMIN: 'Администратор', WAITER: 'Официант', COOK: 'Повар',
}

function AuditValueView({ value, field }: { value: AuditValue; field: string }) {
  if (value === null) return '—'
  if (typeof value === 'boolean') return value ? 'Да' : 'Нет'
  if (typeof value === 'number') {
    if (field.endsWith('_minor')) return money(value)
    if (field.endsWith('_bp')) return percentLabel(value)
    return value
  }
  if (typeof value === 'string') {
    if (field.endsWith('_at') && Number.isFinite(Date.parse(value))) return timeLabel(value)
    return field === 'role' || field.endsWith('state') ? (names[value] ?? value) : value
  }
  if (Array.isArray(value)) {
    return value.length ? <ul>{value.map((entry, index) => <li key={index}>
      <AuditValueView value={entry} field={field} />
    </li>)}</ul> : '—'
  }
  return <AuditFields state={value} />
}

function AuditFields({ state }: { state: AuditState | null }) {
  const entries = Object.entries(state ?? {})
  return entries.length ? <dl className="office-audit-fields">
    {entries.map(([field, value]) => <div key={field}>
      <dt>{fields[field] ?? field}</dt><dd><AuditValueView value={value} field={field} /></dd>
    </div>)}
  </dl> : <p className="office-muted">Нет данных.</p>
}

function AuditDetail({ entry, close }: { entry: AuditEvent; close: () => void }) {
  return <Modal title={actions[entry.action] ?? entry.action} close={close} wide>
    <dl className="office-meta">
      <div><dt>Дата и время (МСК)</dt><dd>{timeLabel(entry.occurred_at)}</dd></div>
      <div><dt>Исполнитель</dt><dd>{entry.actor_name} · ID {entry.actor_id}</dd></div>
      <div><dt>Объект</dt><dd>{subjects[entry.subject_type] ?? entry.subject_type} · {entry.subject_ref}</dd></div>
      {!!entry.reason && <div><dt>Причина</dt><dd>{entry.reason}</dd></div>}
    </dl>
    <div className="office-audit-diff">
      <section><h3>До изменения</h3><AuditFields state={entry.before_state} /></section>
      <section><h3>После изменения</h3><AuditFields state={entry.after_state} /></section>
    </div>
  </Modal>
}

export function AuditLog() {
  const [query, setQuery] = useState('')
  const [selected, setSelected] = useState<AuditEvent>()
  const result = useOfficeData<AuditEvent[]>('audit/', query)
  return <>
    <OfficeFilters apply={next => next === query ? result.refresh() : setQuery(next)}>
      <IdField name="actor_id" label="ID исполнителя" />
      <IdField name="order_id" label="Номер заказа" />
      <label>Действие<select name="action"><option value="">Все</option>
        {Object.entries(actions).map(([code, name]) => <option key={code} value={code}>{name}</option>)}
      </select></label>
      <label>Тип объекта<select name="subject_type"><option value="">Все</option>
        {Object.entries(subjects).map(([code, name]) => <option key={code} value={code}>{name}</option>)}
      </select></label>
      <label>Ссылка на объект<input name="subject_ref" maxLength={100} /></label>
      <DateFields />
    </OfficeFilters>
    <div className="panel office-card">
      <OfficeResult result={result}>{rows => <OfficeRows count={rows.length}>
        <OfficeTable label="События аудита" headers={['Дата и время (МСК)', 'Исполнитель', 'Действие', 'Объект', 'Заказ']}>
          {rows.map(entry => <tr key={entry.id}>
            <td>{timeLabel(entry.occurred_at)}</td><td>{entry.actor_name}</td>
            <td><button className="office-table-link" type="button" onClick={() => setSelected(entry)}>
              {actions[entry.action] ?? entry.action}
            </button></td>
            <td>{subjects[entry.subject_type] ?? entry.subject_type} · {entry.subject_ref}</td>
            <td>{entry.order_id === null ? '—' : `№${entry.order_id}`}</td>
          </tr>)}
        </OfficeTable>
      </OfficeRows>}</OfficeResult>
    </div>
    {selected && <AuditDetail entry={selected} close={() => setSelected(undefined)} />}
  </>
}
