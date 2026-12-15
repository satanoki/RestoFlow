import { useState } from 'react'
import { BarChart3, BookOpen, ClipboardList, History, Users, UtensilsCrossed } from 'lucide-react'
import type { Session } from '../api'
import { AuditLog } from './AuditLog'
import { EmployeeManagement } from './EmployeeManagement'
import { MenuManagement } from './MenuManagement'
import { OrderHistory } from './OrderHistory'
import { OfficeStopList } from './OfficeStopList'
import { SalesReports } from './SalesReports'
import { useOfficeCommands } from './officeCommands'
import './office.css'

const sections = [
  { title: 'Отчёты', icon: BarChart3, screen: SalesReports },
  { title: 'Меню', icon: BookOpen, screen: MenuManagement },
  { title: 'Сотрудники', icon: Users, screen: EmployeeManagement },
  { title: 'История заказов', icon: History, screen: OrderHistory },
  { title: 'Стоп-лист', icon: UtensilsCrossed, screen: OfficeStopList },
  { title: 'Журнал аудита', icon: ClipboardList, screen: AuditLog },
]

export default function OfficeWorkspace({ session }: { session: Session }) {
  const [selected, setSelected] = useState(0)
  const commands = useOfficeCommands(session)
  const section = sections[selected]
  const Screen = section.screen
  const recovery = commands.pending?.path.startsWith('employees/') ? 2 : 1
  const showRecovery = !!commands.pending && selected !== recovery && !(recovery === 1 && selected === 4)

  function select(index: number) {
    commands.clearError()
    setSelected(index)
  }

  return <div className="office-layout">
    <nav className="panel office-navigation" aria-label="Разделы управления">
      {sections.map(({ title, icon: Icon }, index) =>
        <button type="button" key={title} disabled={commands.busy} aria-current={index === selected ? 'page' : undefined}
          className="button" onClick={() => select(index)}>
          <Icon size={18} aria-hidden="true" />
          {title}
        </button>)}
    </nav>
    <section className="office-section" aria-label={section.title}>
      <h2>{section.title}</h2>
      {showRecovery && <div className="connection office-recovery" role="status">
        <span>Есть команда с неизвестным результатом.</span>
        <button type="button" className="button" disabled={commands.busy} onClick={() => select(recovery)}>
          Открыть раздел «{sections[recovery].title}»
        </button>
      </div>}
      <Screen session={session} commands={commands} />
    </section>
  </div>
}
