import { useState } from 'react'
import { Banknote, CreditCard, Download, Receipt, Users, Wallet } from 'lucide-react'
import { CartesianGrid, Cell, Line, LineChart, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Empty } from '../../ui'
import { money } from '../orders/model'
import { salesCsvHref } from './model'
import { DateFields, OfficeFilters, OfficeResult, OfficeTable, dateLabel, percentLabel, useOfficeData } from './officeUI'

type SalesReport = {
  start: string; end: string; revenue_minor: number; sales: number; guests: number; average_minor: number
  cash_minor: number; card_minor: number; cash_bp: number; card_bp: number
  discount_minor: number; cancelled_minor: number
  chart: { bucket: string; revenue_minor: number }[]
  employees: { employee_id: number; name: string; sales: number; revenue_minor: number }[]
  dishes: { item_id: number; name: string; quantity: number }[]
}

const integers = new Intl.NumberFormat('ru-RU')
const rubleAxis = new Intl.NumberFormat('ru-RU', {
  style: 'currency', currency: 'RUB', minimumFractionDigits: 0, maximumFractionDigits: 2,
})
const chartTooltip = { background: 'var(--panel)', borderColor: 'var(--border)', color: 'var(--text)' }
const chartTick = { fill: 'var(--muted)' }
const bucketLabel = (label: string) => label.includes('-') ? dateLabel(label).slice(0, 5) : label

function Revenue({ chart }: { chart: SalesReport['chart'] }) {
  // The API returns only buckets with sales. Use their actual spacing on the time axis.
  const points = chart.map(row => ({
    ...row, position: row.bucket.includes('-') ? Date.parse(row.bucket) : Number(row.bucket.slice(0, 2)),
  }))
  const labels = new Map(points.map(point => [point.position, point.bucket]))
  return <section className="panel office-card">
    <h3>Выручка за период</h3>
    {chart.length ? <div className="office-chart" aria-label="График выручки">
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={points} margin={{ top: 10, right: 12, bottom: 4, left: 8 }} accessibilityLayer>
          <CartesianGrid vertical={false} stroke="var(--border)" strokeDasharray="3 5" />
          <XAxis dataKey="position" type="number" domain={['dataMin', 'dataMax']} ticks={points.map(point => point.position)}
            tickFormatter={value => bucketLabel(labels.get(Number(value)) ?? '')} tick={chartTick} minTickGap={20} />
          <YAxis tick={chartTick} tickFormatter={value => rubleAxis.format(Number(value) / 100)} width={85} />
          <Tooltip contentStyle={chartTooltip} labelStyle={{ color: 'var(--muted)' }}
            labelFormatter={value => {
              const label = labels.get(Number(value)) ?? ''
              return label.includes('-') ? dateLabel(label) : label
            }}
            formatter={value => [money(Number(value)), 'Выручка']} />
          <Line type="linear" dataKey="revenue_minor" name="Выручка" stroke="var(--accent)" strokeWidth={3}
            dot={{ r: 3, fill: 'var(--accent)' }} isAnimationActive={false} />
        </LineChart>
      </ResponsiveContainer>
    </div> : <Empty>За период продаж не было.</Empty>}
  </section>
}

function PaymentSplit({ report }: { report: SalesReport }) {
  const methods = [
    { name: 'Наличные', amount: report.cash_minor, share: report.cash_bp, color: 'var(--accent)', icon: Banknote },
    { name: 'Карта', amount: report.card_minor, share: report.card_bp, color: 'var(--office-blue)', icon: CreditCard },
  ]
  const withAmounts = methods.filter(method => method.amount > 0)
  return <section className="panel office-card">
    <h3>Способы оплаты</h3>
    {withAmounts.length ? <div className="office-pie" aria-label="Распределение способов оплаты">
      <ResponsiveContainer width="100%" height="100%">
        <PieChart accessibilityLayer>
          <Pie data={withAmounts} dataKey="amount" nameKey="name" innerRadius="57%" outerRadius="84%"
            stroke="none" isAnimationActive={false}>
            {withAmounts.map(method => <Cell key={method.name} fill={method.color} />)}
          </Pie>
          <Tooltip contentStyle={chartTooltip} itemStyle={{ color: 'var(--text)' }}
            formatter={value => money(Number(value))} />
        </PieChart>
      </ResponsiveContainer>
    </div> : <Empty>Платежей за период нет.</Empty>}
    <dl className="office-payment-legend">
      {methods.map(({ name, amount, share, color, icon: Icon }) => <div key={name}>
        <dt><Icon size={17} color={color} aria-hidden="true" />{name}</dt>
        <dd>{money(amount)} <span>{percentLabel(share)}</span></dd>
      </div>)}
    </dl>
  </section>
}

function SalesSummary({ report }: { report: SalesReport }) {
  const metrics = [
    { name: 'Выручка', value: money(report.revenue_minor), icon: Wallet },
    { name: 'Закрытые заказы', value: integers.format(report.sales), icon: Receipt },
    { name: 'Гости', value: integers.format(report.guests), icon: Users },
    { name: 'Средний чек', value: money(report.average_minor), icon: Banknote },
  ]
  return <>
    <dl className="office-metrics">
      {metrics.map(({ name, value, icon: Icon }) => <div key={name} className="panel office-metric">
        <dt><Icon size={17} aria-hidden="true" />{name}</dt><dd>{value}</dd>
      </div>)}
    </dl>
    <div className="office-charts"><Revenue chart={report.chart} /><PaymentSplit report={report} /></div>
    <dl className="panel office-totals">
      <div><dt>Скидки</dt><dd>{money(report.discount_minor)}</dd></div>
      <div><dt>Отменённые позиции</dt><dd>{money(report.cancelled_minor)}</dd></div>
    </dl>
    <div className="office-rankings">
      <section className="panel office-card">
        <h3>Популярные блюда</h3>
        {report.dishes.length ? <OfficeTable label="Популярные блюда" headers={['Блюдо', 'Количество']}>
          {report.dishes.map(dish => <tr key={dish.item_id}><td>{dish.name}</td><td>{integers.format(dish.quantity)}</td></tr>)}
        </OfficeTable> : <Empty>Проданных блюд за период нет.</Empty>}
      </section>
      <section className="panel office-card">
        <h3>Продажи по сотрудникам</h3>
        {report.employees.length ? <OfficeTable label="Продажи по сотрудникам" headers={['Сотрудник', 'Заказы', 'Выручка']}>
          {report.employees.map(employee => <tr key={employee.employee_id}>
            <td>{employee.name}</td><td>{integers.format(employee.sales)}</td><td>{money(employee.revenue_minor)}</td>
          </tr>)}
        </OfficeTable> : <Empty>Продаж по сотрудникам за период нет.</Empty>}
      </section>
    </div>
  </>
}

export function SalesReports() {
  const [period, setPeriod] = useState('today')
  const [query, setQuery] = useState('period=today')
  const report = useOfficeData<SalesReport>('reports/sales/', query)
  return <>
    <OfficeFilters apply={next => next === query ? report.refresh() : setQuery(next)}>
      <label>Период<select name="period" value={period} onChange={event => setPeriod(event.target.value)}>
        <option value="today">Сегодня</option><option value="yesterday">Вчера</option>
        <option value="week">Эта неделя</option><option value="month">Этот месяц</option>
        <option value="">Произвольный период</option>
      </select></label>
      {!period && <DateFields required />}
    </OfficeFilters>
    <OfficeResult result={report}>{value => <>
      <div className="office-report-period">
        <p>Период отчёта <strong>{dateLabel(value.start)} — {dateLabel(value.end)}</strong> (МСК)</p>
        {report.fresh && <a className="button" href={salesCsvHref(value)} download="sales.csv">
          <Download size={18} aria-hidden="true" />Скачать CSV
        </a>}
      </div>
      <SalesSummary report={value} />
    </>}</OfficeResult>
  </>
}
