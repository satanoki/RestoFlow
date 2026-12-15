import { useState } from 'react'
import { BarChart3, BookOpen, ClipboardList, History, Users, UtensilsCrossed } from 'lucide-react'
import type { Session } from '../api'
import { AuditLog } from './AuditLog'
import { OrderHistory } from './OrderHistory'
import { SalesReports } from './SalesReports'
import './office.css'

const sections = [
  { title: 'Отчёты', icon: BarChart3, screen: SalesReports },
  { title: 'Меню', icon: BookOpen },
  { title: 'Сотрудники', icon: Users },
  { title: 'История заказов', icon: History, screen: OrderHistory },
  { title: 'Стоп-лист', icon: UtensilsCrossed },
  { title: 'Журнал аудита', icon: ClipboardList, screen: AuditLog },
]

export default function OfficeWorkspace({ session }: { session: Session }) {
  const [selected, setSelected] = useState(0)
  const section = sections[selected]
  const Screen = section.screen
  return <div className="office-layout">
    <nav className="panel office-navigation" aria-label="Разделы управления">
      {sections.map(({ title, icon: Icon, screen }, index) =>
        <button type="button" key={title} disabled={!screen} aria-current={index === selected ? 'page' : undefined}
          className="button" onClick={() => setSelected(index)}>
          <Icon size={18} aria-hidden="true" />
          <span>{title}{!screen && <small>Недоступно</small>}</span>
        </button>)}
    </nav>
    <section className="office-section" aria-label={section.title}>
      <h2>{section.title}</h2>
      {Screen && <Screen session={session} />}
    </section>
  </div>
}
