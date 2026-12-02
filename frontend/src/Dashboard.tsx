import { useState } from 'react'
import { ArrowRight, Banknote, ClipboardList, CreditCard, Plus, Timer } from 'lucide-react'
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { endpoint, localDate, money } from './api'
import type { OrderList, Report } from './api'
import type { OpenOrder } from './Orders'
import { Badge, Empty, Failure, Heading, Loading, useData } from './ui'

function Metrics({ report, overview }: { report: Report; overview: boolean }) {
  const values = [
    { label: 'Выручка', value: money(report.revenue), icon: Banknote },
    { label: overview ? 'Заказы' : 'Завершённые продажи', value: overview ? report.orders : report.sales, icon: ClipboardList },
    { label: 'Средний чек', value: money(report.average), icon: CreditCard },
    ...(overview ? [{ label: 'Активные заказы', value: report.active, icon: Timer }] : []),
  ]
  return <div className="metrics">{values.map(({ label, value, icon: Icon }) =>
    <article className="panel metric" key={label}><div className="row-between"><span>{label}</span><span className="tile-symbol"><Icon size={19} /></span></div><strong>{value}</strong></article>)}</div>
}

function SalesChart({ report }: { report: Report }) {
  const [mode, setMode] = useState<'revenue' | 'sales'>('revenue')
  return <section className="panel chart">
    <div className="row-between"><h2>Динамика продаж</h2><label className="sr-only" htmlFor="chart-mode">Показатель</label>
      <select id="chart-mode" value={mode} onChange={event => setMode(event.target.value as typeof mode)}>
        <option value="revenue">Выручка</option><option value="sales">Количество</option>
      </select></div>
    <div className="chart-body" aria-label="График продаж по дням">
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={report.series} margin={{ top: 16, right: 12, bottom: 5, left: 5 }}>
          <CartesianGrid stroke="var(--line)" vertical={false} strokeDasharray="4 5" />
          <XAxis dataKey="day" tickFormatter={localDate} tick={{ fill: 'var(--muted)', fontSize: 12 }} axisLine={false} tickLine={false} minTickGap={18} />
          <YAxis width={72} allowDecimals={false} tick={{ fill: 'var(--muted)', fontSize: 12 }} axisLine={false} tickLine={false}
            tickFormatter={value => mode === 'revenue' ? money(value) : String(value)} />
          <Tooltip contentStyle={{ background: 'var(--surface)', borderColor: 'var(--line)', borderRadius: 10, color: 'var(--text)' }}
            labelFormatter={value => localDate(String(value))} formatter={value => mode === 'revenue' ? money(Number(value)) : Number(value)} />
          <Area dataKey={mode} name={mode === 'revenue' ? 'Выручка' : 'Продажи'} type="monotone" stroke="var(--accent)" strokeWidth={2}
            fill="var(--accent-soft)" dot={report.series.length === 1} isAnimationActive={false} />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  </section>
}

function Popular({ report }: { report: Report }) {
  return <section className="panel popular"><h2>Популярные блюда</h2>
    {!report.popular.length ? <Empty>За период продаж нет.</Empty> : <ol>{report.popular.map((item, index) =>
      <li key={item.dish_id + item.name}><span className="rank">{index + 1}</span><span>{item.name}</span><strong>{item.quantity} шт.</strong></li>)}</ol>}
  </section>
}

function ActiveOrders({ revision, open }: { revision: number; open: OpenOrder }) {
  const { data, error, reload } = useData<OrderList>('orders/?active=true', revision, 12_000)
  return <section className="panel active-list"><h2>Активные заказы</h2>
    {error && <Failure text={error} retry={reload} />}{!error && !data && <Loading />}
    {data && (data.orders.length ? <div className="table-scroll"><table><thead><tr><th>Заказ</th><th>Обслуживание</th><th>Статус</th><th>Сумма</th><th><span className="sr-only">Действие</span></th></tr></thead>
      <tbody>{data.orders.slice(0, 6).map(order => <tr key={order.id}><td><button className="link" onClick={() => open(order.id)}>№{order.id}</button></td>
        <td>{order.table_number ? 'Стол ' + order.table_number : 'Навынос'}</td><td><Badge status={order.status} /></td>
        <td className="amount">{money(order.total)}</td><td><button className="icon-button" aria-label={'Открыть заказ №' + order.id} onClick={() => open(order.id)}><ArrowRight size={17} /></button></td>
      </tr>)}</tbody></table></div> : <Empty>Активных заказов нет.</Empty>)}
  </section>
}

function dateBefore(day: string, days: number) {
  const date = new Date(day + 'T00:00:00Z')
  date.setUTCDate(date.getUTCDate() - days)
  return date.toISOString().slice(0, 10)
}

export function Dashboard({ today, revision, open, create, overview }: {
  today: string; revision: number; open: OpenOrder; create: () => void; overview: boolean
}) {
  const [range, setRange] = useState({ start: dateBefore(today, 6), end: today })
  const { data, error, reload } = useData<Report>(endpoint('report/', range), revision, overview ? 12_000 : 0)
  return <>
    <Heading title={overview ? 'Обзор' : 'Отчёты'}>
      {overview && <button className="button primary" onClick={create}><Plus size={19} /> Новый заказ</button>}
    </Heading>
    <div className="panel filter-bar date-filters">
      <label>С<input type="date" value={range.start} onChange={event => setRange({ ...range, start: event.target.value })} /></label>
      <label>По<input type="date" value={range.end} onChange={event => setRange({ ...range, end: event.target.value })} /></label>
      <button className="button secondary small" onClick={() => setRange({ start: today, end: today })}>Сегодня</button>
      <button className="button secondary small" onClick={() => setRange({ start: dateBefore(today, 6), end: today })}>7 дней</button>
      <button className="button secondary small" onClick={() => setRange({ start: dateBefore(today, 29), end: today })}>30 дней</button>
    </div>
    {error && <Failure text={error} retry={reload} />}{!data && !error && <Loading />}
    {data && <><Metrics report={data} overview={overview} />
      <div className="dashboard-grid"><SalesChart report={data} /><Popular report={data} /></div></>}
    {overview && <ActiveOrders revision={revision} open={open} />}
  </>
}
