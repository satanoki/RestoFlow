import { useState } from 'react'
import { Pencil, Plus } from 'lucide-react'
import { api, money, roles } from './api'
import type { Category, Dish, Employee } from './api'
import type { Changed } from './Orders'
import { Empty, Failure, Heading, Loading, message, Modal, Search, useData } from './ui'

type Mode =
  | { kind: 'category'; value?: Category }
  | { kind: 'dish'; value?: Dish }
  | { kind: 'employee'; value?: Employee }

const labels = { category: ['Новая категория', 'Изменить категорию', 'categories/'],
  dish: ['Новое блюдо', 'Изменить блюдо', 'dishes/'],
  employee: ['Новый сотрудник', 'Изменить сотрудника', 'employees/'] } as const

function Editor({ mode, categories, close, saved }: { mode: Mode; categories: Category[]; close: () => void; saved: () => void }) {
  const [failure, setFailure] = useState('')
  const [busy, setBusy] = useState(false)
  const [createTitle, editTitle, resource] = labels[mode.kind]
  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const field = (name: string) => String(form.get(name) || '')
    setFailure('')
    setBusy(true)
    try {
      let body: Record<string, unknown> = { name: field('name') }
      if (mode.kind === 'dish') body = { ...body, price: Math.round(Number(field('price')) * 100),
        category: Number(field('category')), available: form.has('available') }
      if (mode.kind === 'employee') {
        body = { username: field('username'), first_name: field('first_name'), last_name: field('last_name'),
          role: field('role'), is_active: form.has('is_active') }
        if (field('password')) body.password = field('password')
      }
      await api(resource + (mode.value ? mode.value.id + '/' : ''), mode.value ? 'PATCH' : 'POST', body)
      saved()
    } catch (error) { setFailure(message(error)) }
    finally { setBusy(false) }
  }
  return <Modal title={mode.value ? editTitle : createTitle} close={close}><form className="stack-form" onSubmit={submit}>
    {failure && <Failure text={failure} />}
    {mode.kind !== 'employee' && <label>Название<input autoFocus name="name" required maxLength={mode.kind === 'dish' ? 120 : 100} defaultValue={mode.value?.name} /></label>}
    {mode.kind === 'dish' && <>
      <label>Категория<select name="category" required defaultValue={mode.value?.category ?? ''}>
        <option value="" disabled>Выберите категорию</option>{categories.map(category => <option key={category.id} value={category.id}>{category.name}</option>)}
      </select></label>
      <label>Цена, ₽<input name="price" type="number" step="0.01" min="0.01" max="1000000" required defaultValue={mode.value && mode.value.price / 100} /></label>
      <label className="check"><input name="available" type="checkbox" defaultChecked={mode.value?.available ?? true} /> Доступно для заказа</label>
    </>}
    {mode.kind === 'employee' && <>
      <label>Логин<input autoFocus name="username" required maxLength={150} defaultValue={mode.value?.username} /></label>
      <div className="form-pair"><label>Имя<input name="first_name" maxLength={150} defaultValue={mode.value?.first_name} /></label>
        <label>Фамилия<input name="last_name" maxLength={150} defaultValue={mode.value?.last_name} /></label></div>
      <label>Роль<select name="role" defaultValue={mode.value?.role ?? 'waiter'}>{Object.entries(roles).map(([id, role]) => <option key={id} value={id}>{role}</option>)}</select></label>
      <label>{mode.value ? 'Новый пароль' : 'Пароль'}<input name="password" type="password" autoComplete="new-password" required={!mode.value}
        minLength={8} maxLength={128} placeholder={mode.value ? 'Оставьте пустым, чтобы сохранить текущий' : 'Минимум 8 символов'} /></label>
      <label className="check"><input name="is_active" type="checkbox" defaultChecked={mode.value?.is_active ?? true} /> Может входить в систему</label>
    </>}
    <div className="modal-actions"><button type="button" className="button secondary" onClick={close}>Закрыть</button><button className="button primary" disabled={busy}>
      {busy ? 'Сохранение…' : 'Сохранить'}</button></div>
  </form></Modal>
}

export function Menu({ revision, changed }: { revision: number; changed: Changed }) {
  const categories = useData<Category[]>('categories/', revision)
  const dishes = useData<Dish[]>('dishes/', revision)
  const [search, setSearch] = useState('')
  const [category, setCategory] = useState(0)
  const [mode, setMode] = useState<Mode>()
  const rows = dishes.data?.filter(dish => (!category || dish.category === category) && dish.name.toLowerCase().includes(search.trim().toLowerCase()))
  const error = categories.error || dishes.error
  return <>
    <Heading title="Меню"><div className="heading-actions"><button className="button secondary" onClick={() => setMode({ kind: 'category' })}><Plus size={17} /> Категория</button>
      <button className="button primary" disabled={!categories.data?.length} onClick={() => setMode({ kind: 'dish' })}><Plus size={17} /> Блюдо</button></div></Heading>
    {error && <Failure text={error} retry={() => { categories.reload(); dishes.reload() }} />}
    {!categories.data && !error && <Loading />}
    {categories.data && <section className="panel categories"><h2>Категории</h2>
      {!categories.data.length && <Empty>Создайте первую категорию.</Empty>}
      <div>{categories.data.map(value => <button key={value.id} className="button secondary small" onClick={() => setMode({ kind: 'category', value })}>{value.name}<Pencil size={14} /></button>)}</div>
    </section>}
    <div className="panel filter-bar"><Search value={search} change={setSearch} placeholder="Поиск блюда" />
      <label>Категория<select value={category} onChange={event => setCategory(Number(event.target.value))}><option value="0">Все категории</option>
        {categories.data?.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label></div>
    {rows && <div className="panel records">{rows.length ? <div className="table-scroll"><table><thead><tr><th>Блюдо</th><th>Категория</th><th>Цена</th><th>Доступность</th><th><span className="sr-only">Действие</span></th></tr></thead>
      <tbody>{rows.map(value => <tr key={value.id}><td><button className="link" onClick={() => setMode({ kind: 'dish', value })}>{value.name}</button></td>
        <td>{categories.data?.find(item => item.id === value.category)?.name}</td><td className="amount">{money(value.price)}</td><td>{value.available ? 'Доступно' : 'Скрыто'}</td>
        <td><button className="icon-button" aria-label={'Изменить блюдо ' + value.name} onClick={() => setMode({ kind: 'dish', value })}><Pencil size={16} /></button></td>
      </tr>)}</tbody></table></div> : <Empty>Блюда не найдены.</Empty>}</div>}
    {mode && <Editor mode={mode} categories={categories.data ?? []} close={() => setMode(undefined)} saved={() => { setMode(undefined); changed('Меню обновлено.') }} />}
  </>
}

export function Staff({ revision, changed }: { revision: number; changed: Changed }) {
  const { data, error, reload } = useData<Employee[]>('employees/', revision)
  const [mode, setMode] = useState<Mode>()
  return <>
    <Heading title="Сотрудники"><button className="button primary" onClick={() => setMode({ kind: 'employee' })}><Plus size={18} /> Сотрудник</button></Heading>
    {error && <Failure text={error} retry={reload} />}{!data && !error && <Loading />}
    {data && <div className="panel records">{data.length ? <div className="table-scroll"><table><thead><tr><th>Сотрудник</th><th>Логин</th><th>Роль</th><th>Доступ</th><th><span className="sr-only">Действие</span></th></tr></thead>
      <tbody>{data.map(value => <tr key={value.id}><td><button className="link" onClick={() => setMode({ kind: 'employee', value })}>
        {[value.first_name, value.last_name].filter(Boolean).join(' ') || value.username}</button></td>
        <td>{value.username}</td><td>{roles[value.role]}</td><td>{value.is_active ? 'Активен' : 'Отключён'}</td>
        <td><button className="icon-button" aria-label={'Изменить сотрудника ' + value.username} onClick={() => setMode({ kind: 'employee', value })}><Pencil size={16} /></button></td>
      </tr>)}</tbody></table></div> : <Empty>Сотрудники ещё не добавлены.</Empty>}</div>}
    {mode && <Editor mode={mode} categories={[]} close={() => setMode(undefined)} saved={() => { setMode(undefined); changed('Учётная запись сохранена.') }} />}
  </>
}
