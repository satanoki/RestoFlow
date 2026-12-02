import { useState } from 'react'
import { ArrowRight, Check, Clock3, CreditCard, Minus, Plus, ShoppingBag, Utensils } from 'lucide-react'
import { api, endpoint, money, payments, statuses, timestamp } from './api'
import type { Category, Dish, Order, OrderList, Payment, Status, Table, User } from './api'
import { Badge, Empty, Failure, Heading, Loading, message, Modal, Pages, Search, useData } from './ui'

export type Changed = (text: string) => void
export type OpenOrder = (id: number) => void
const next: Partial<Record<Status, Status>> = { new: 'accepted', accepted: 'cooking', cooking: 'ready', ready: 'served', served: 'completed' }
const actions: Partial<Record<Status, string>> = { accepted: 'Принять', cooking: 'Начать готовить', ready: 'Отметить готовым', served: 'Выдать', completed: 'Завершить' }
const place = (order: Order) => order.table_number ? 'Стол ' + order.table_number : 'Навынос'
const canEdit = (order: Order) => ['new', 'accepted'].includes(order.status)

export function Tables({ revision, open, create }: { revision: number; open: OpenOrder; create: (table: number) => void }) {
  const { data, error, reload } = useData<Table[]>('tables/', revision, 12_000)
  return <>
    <Heading title="Столы"><p>{data ? data.filter(table => !table.active_order).length + ' свободно из ' + data.length : 'Зал ресторана'}</p></Heading>
    {error && <Failure text={error} retry={reload} />}
    {!data && !error && <Loading />}
    {data && !data.length && <Empty>Столы пока не настроены.</Empty>}
    <div className="tables-grid">{data?.map(table => <button key={table.id} className={'panel table-card ' + (table.active_order ? 'occupied' : '')}
      onClick={() => table.active_order ? open(table.active_order) : create(table.id)}>
      <span className="tile-symbol"><Utensils size={21} /></span>
      <strong>Стол {table.number}</strong><span>{table.seats} места</span>
      <span className="availability"><i />{table.active_order ? 'Занят · заказ №' + table.active_order : 'Свободен'}</span>
    </button>)}</div>
  </>
}

export function Orders({ revision, open, create, zone }: { revision: number; open: OpenOrder; create: () => void; zone: string }) {
  const [filters, setFilters] = useState({ search: '', status: '', start: '', end: '', page: '1' })
  const { data, error, reload } = useData<OrderList>(endpoint('orders/', filters), revision)
  const filter = (key: keyof typeof filters, value: string) => setFilters(old => ({ ...old, page: '1', [key]: value }))
  return <>
    <Heading title="История заказов"><button className="button primary" onClick={create}><Plus size={18} /> Новый заказ</button></Heading>
    <div className="panel filter-bar">
      <Search value={filters.search} change={value => filter('search', value)} placeholder="Номер, блюдо или комментарий" />
      <label>Статус<select value={filters.status} onChange={event => filter('status', event.target.value)}>
        <option value="">Все статусы</option>{Object.entries(statuses).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
      </select></label>
      <label>С<input type="date" value={filters.start} onChange={event => filter('start', event.target.value)} /></label>
      <label>По<input type="date" value={filters.end} onChange={event => filter('end', event.target.value)} /></label>
    </div>
    {error && <Failure text={error} retry={reload} />}
    {!data && !error && <Loading />}
    {data && <div className="panel records">
      {data.orders.length ? <div className="table-scroll"><table><thead><tr><th>Заказ</th><th>Тип</th><th>Создан</th><th>Статус</th><th>Сумма</th><th><span className="sr-only">Действие</span></th></tr></thead>
      <tbody>{data.orders.map(order => <tr key={order.id}><td><button className="link" onClick={() => open(order.id)}>№{order.id}</button></td>
        <td>{place(order)}</td><td>{timestamp(order.created_at, zone)}</td><td><Badge status={order.status} /></td>
        <td className="amount">{money(order.total)}</td><td><button className="icon-button" aria-label={'Открыть заказ №' + order.id} onClick={() => open(order.id)}><ArrowRight size={17} /></button></td>
      </tr>)}</tbody></table></div> : <Empty>Заказы не найдены.</Empty>}
      <Pages page={Number(filters.page)} count={data.count} onPage={page => filter('page', String(page))} />
    </div>}
  </>
}

export function Kitchen({ revision, changed, open, zone }: { revision: number; changed: Changed; open: OpenOrder; zone: string }) {
  const [page, setPage] = useState(1)
  const [filter, setFilter] = useState('')
  const [busy, setBusy] = useState<number | null>(null)
  const [failure, setFailure] = useState('')
  const { data, error, reload } = useData<OrderList>(endpoint('orders/', { kitchen: 'true', status: filter, page: String(page) }), revision, 8_000)
  async function advance(order: Order, status: Status) {
    setFailure('')
    setBusy(order.id)
    try {
      await api('orders/' + order.id + '/status/', 'POST', { version: order.version, status })
      changed('Статус заказа обновлён.')
    } catch (error) {
      setFailure(message(error))
      reload()
    } finally { setBusy(null) }
  }
  return <>
    <Heading title="Кухня"><label>Этап<select value={filter} onChange={event => { setFilter(event.target.value); setPage(1) }}>
      <option value="">Все активные</option>{(['new', 'accepted', 'cooking', 'ready'] as const).map(status => <option key={status} value={status}>{statuses[status]}</option>)}
    </select></label></Heading>
    {error && <Failure text={error} retry={reload} />}{failure && <Failure text={failure} />}
    {!data && !error && <Loading />}
    {data && !data.orders.length && <Empty>На этом этапе заказов пока нет.</Empty>}
    <div className="kitchen-grid">{data?.orders.map(order => {
      const target = next[order.status]
      return <article className={'panel ticket stripe-' + order.status} key={order.id}>
        <div className="row-between"><button className="link ticket-number" onClick={() => open(order.id)}>№{order.id}</button><Badge status={order.status} /></div>
        <div className="subtle ticket-meta"><span>{place(order)}</span><span><Clock3 size={14} />{timestamp(order.created_at, zone)}</span></div>
        <ul className="ticket-items">{order.items.map(item => <li key={item.id}><strong>{item.quantity} ×</strong><span>{item.name}{item.comment && <small>{item.comment}</small>}</span></li>)}</ul>
        {order.comment && <p className="note">{order.comment}</p>}
        {target && ['accepted', 'cooking', 'ready'].includes(target) &&
          <button className="button primary" disabled={busy !== null} onClick={() => void advance(order, target)}><Check size={17} />{actions[target]}</button>}
      </article>
    })}</div>
    {data && <Pages page={page} count={data.count} onPage={setPage} />}
  </>
}

export function OrderDetail({ id, user, zone, revision, changed, close, edit }: {
  id: number; user: User; zone: string; revision: number; changed: Changed; close: () => void; edit: (order: Order) => void
}) {
  const { data: order, error, reload } = useData<Order>('orders/' + id + '/', revision)
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState('')
  const [cancel, setCancel] = useState(false)
  const [payment, setPayment] = useState<Payment>('card')
  const target = order && next[order.status]
  const kitchenAction = target && ['accepted', 'cooking', 'ready'].includes(target)
  const allowed = user.role === 'admin' || (user.role === 'cook' ? kitchenAction : !kitchenAction)
  async function act(action: 'status' | 'payment', value: Status | Payment) {
    if (!order) return
    setBusy(true)
    setFailure('')
    try {
      await api('orders/' + id + '/' + action + '/', 'POST', { version: order.version, [action]: value })
      setCancel(false)
      changed(action === 'payment' ? 'Оплата зафиксирована.' : 'Статус заказа обновлён.')
    } catch (error) { setFailure(message(error)); reload() }
    finally { setBusy(false) }
  }
  return <Modal title={'Заказ №' + id} close={close}>
    {error && <Failure text={error} retry={reload} />}{failure && <Failure text={failure} />}
    {!order && !error && <Loading />}
    {order && <>
      <div className="row-between detail-meta"><div><strong>{place(order)}</strong><p className="subtle">{timestamp(order.created_at, zone)} · {order.employee_name}</p></div><Badge status={order.status} /></div>
      <div className="detail-lines">{order.items.map(item => <div key={item.id} className="row-between"><span><strong>{item.quantity} × {item.name}</strong>{item.comment && <small>{item.comment}</small>}</span><span>{money(item.price * item.quantity)}</span></div>)}</div>
      {order.comment && <p className="note">{order.comment}</p>}
      <div className="row-between total"><strong>Итого</strong><strong>{money(order.total)}</strong></div>
      {order.payment && <p className="payment-label"><CreditCard size={16} /> Оплачено · {payments[order.payment]}</p>}
      {order.status === 'served' && !order.paid_at && user.role !== 'cook' &&
        <div className="row-between pay-row"><label>Способ оплаты<select value={payment} onChange={event => setPayment(event.target.value as Payment)}>
          {Object.entries(payments).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
        </select></label><button className="button primary" disabled={busy} onClick={() => void act('payment', payment)}>Подтвердить оплату</button></div>}
      {cancel ? <div className="confirm-row"><strong>Отменить заказ?</strong><button className="button secondary" onClick={() => setCancel(false)}>Назад</button>
        <button className="button danger" disabled={busy} onClick={() => void act('status', 'cancelled')}>Подтвердить отмену</button></div> :
        <div className="modal-actions">
          {user.role !== 'cook' && !order.paid_at && !['cancelled', 'completed'].includes(order.status) &&
            <button className="button secondary danger-text" disabled={busy} onClick={() => setCancel(true)}>Отменить</button>}
          {user.role !== 'cook' && canEdit(order) && <button className="button secondary" disabled={busy} onClick={() => edit(order)}>Изменить состав</button>}
          {target && allowed && (target !== 'completed' || order.paid_at) &&
            <button className="button primary" disabled={busy} onClick={() => void act('status', target)}>{actions[target]}</button>}
        </div>}
    </>}
  </Modal>
}

type Line = { dish: number; name: string; price: number; quantity: number; comment: string }

export function Composer({ initialTable, order, close, saved }: {
  initialTable?: number; order?: Order; close: () => void; saved: (order: Order) => void
}) {
  const categories = useData<Category[]>('categories/')
  const dishes = useData<Dish[]>('dishes/')
  const tables = useData<Table[]>('tables/')
  const [requestId] = useState(() => crypto.randomUUID())
  const [table, setTable] = useState(order?.table ?? initialTable ?? 0)
  const [search, setSearch] = useState('')
  const [category, setCategory] = useState(0)
  const [comment, setComment] = useState(order?.comment ?? '')
  const [lines, setLines] = useState<Line[]>(order?.items ?? [])
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState('')
  const total = lines.reduce((sum, line) => sum + line.price * line.quantity, 0)
  const available = dishes.data?.filter(dish => dish.available && (!category || dish.category === category) &&
    dish.name.toLowerCase().includes(search.trim().toLowerCase()))
  function add(dish: Dish) {
    setLines(current => current.some(line => line.dish === dish.id)
      ? current.map(line => line.dish === dish.id ? { ...line, quantity: Math.min(99, line.quantity + 1) } : line)
      : [...current, { dish: dish.id, name: dish.name, price: dish.price, quantity: 1, comment: '' }])
  }
  function changeQuantity(id: number, step: number) {
    setLines(current => current.map(line => line.dish === id ? { ...line, quantity: Math.min(99, line.quantity + step) } : line).filter(line => line.quantity > 0))
  }
  async function submit(event: React.FormEvent) {
    event.preventDefault()
    if (!lines.length || busy) return
    setBusy(true)
    setFailure('')
    const data = { comment, items: lines.map(({ dish, quantity, comment }) => ({ dish, quantity, comment })) }
    try {
      const result = await api<Order>(order ? 'orders/' + order.id + '/edit/' : 'orders/', 'POST',
        order ? { ...data, version: order.version } : { ...data, table: table || null, request_id: requestId })
      saved(result)
    } catch (error) { setFailure(message(error)); tables.reload() }
    finally { setBusy(false) }
  }
  return <Modal title={order ? 'Состав заказа №' + order.id : 'Новый заказ'} close={close} wide>
    <form onSubmit={submit}>
      {failure && <Failure text={failure} />}
      {(categories.error || dishes.error || tables.error) && <Failure text={categories.error || dishes.error || tables.error || ''}
        retry={() => { dishes.reload(); categories.reload(); tables.reload() }} />}
      <div className="composer">
        <section>
          <div className="composer-filters"><Search value={search} change={setSearch} placeholder="Поиск блюда" />
            <label className="sr-only" htmlFor="order-category">Категория</label><select id="order-category" value={category} onChange={event => setCategory(Number(event.target.value))}>
              <option value="0">Все категории</option>{categories.data?.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
            </select></div>
          <div className="dish-picker">{available?.map(dish => <button type="button" className="dish-choice" key={dish.id} onClick={() => add(dish)}>
            <span><strong>{dish.name}</strong><small>{money(dish.price)}</small></span><Plus size={17} /></button>)}</div>
          {!dishes.data && !dishes.error && <Loading />}{available?.length === 0 && <Empty>Подходящих блюд нет.</Empty>}
        </section>
        <section className="basket">
          <div className="row-between"><h3><ShoppingBag size={18} /> Состав</h3></div>
          {order ? <p className="subtle">{place(order)}</p> : <label>Способ обслуживания<select value={table} onChange={event => setTable(Number(event.target.value))}>
            <option value="0">Навынос</option>{tables.data?.filter(item => !item.active_order || item.id === table).map(item =>
              <option key={item.id} disabled={!!item.active_order} value={item.id}>Стол {item.number}{item.active_order ? ' · занят' : ''}</option>)}
          </select></label>}
          {!lines.length && <p className="subtle">Выберите блюда из меню.</p>}
          <div className="basket-lines">{lines.map(line => <div key={line.dish} className="basket-item">
            <div className="row-between"><strong>{line.name}</strong><span>{money(line.quantity * line.price)}</span></div>
            <div className="row-between"><input value={line.comment} aria-label={'Комментарий к позиции «' + line.name + '»'} maxLength={250}
              placeholder="Комментарий к блюду" onChange={event => setLines(old => old.map(item => item.dish === line.dish ? { ...item, comment: event.target.value } : item))} />
              <div className="stepper"><button type="button" aria-label={'Уменьшить — ' + line.name} onClick={() => changeQuantity(line.dish, -1)}><Minus size={15} /></button>
              <span>{line.quantity}</span><button type="button" aria-label={'Увеличить — ' + line.name} disabled={line.quantity >= 99} onClick={() => changeQuantity(line.dish, 1)}><Plus size={15} /></button></div></div>
          </div>)}</div>
          <label>Комментарий к заказу<textarea maxLength={500} value={comment} onChange={event => setComment(event.target.value)} /></label>
          <div className="row-between total"><strong>Итого</strong><strong>{money(total)}</strong></div>
        </section>
      </div>
      <div className="modal-actions"><button type="button" className="button secondary" onClick={close}>Закрыть</button>
        <button className="button primary" disabled={busy || !lines.length || (!order && table !== 0 && !tables.data)}>
          {busy ? 'Сохранение…' : order ? 'Сохранить состав' : 'Создать заказ'}
        </button></div>
    </form>
  </Modal>
}
