import { Clock3, Users } from 'lucide-react'
import { Empty } from '../../ui'
import { money, timeLabel } from './model'
import type { FloorTable, TableStatus } from './model'

const states: Record<TableStatus, string> = {
  FREE: 'Свободен', TAKING_ORDER: 'Приём заказа', SENT: 'Отправлен', BILL_REQUESTED: 'Пречек',
}

export function FloorMap({ tables, onSelect, disabled }: {
  tables: FloorTable[]; onSelect: (table: FloorTable) => void; disabled: boolean;
}) {
  if (!tables.length) return <Empty>Столы по этому фильтру отсутствуют.</Empty>
  return <div className="floor-scroll">
    <div className="floor-grid" aria-label="Карта основного зала">
      {tables.map(table => <button type="button" className={`floor-table floor-${table.status}`}
        style={{ gridColumn: table.grid_col + 1, gridRow: table.grid_row + 1 }}
        key={table.id} disabled={disabled} onClick={() => onSelect(table)}>
        <span className="floor-table-heading"><strong>Стол {table.label}</strong><span>{states[table.status]}</span></span>
        {table.order && <span className="floor-details">
          <span>{table.order.responsible_name}</span>
          <span className="floor-meta">
            <span aria-label={`Гостей: ${table.order.guest_count}`}><Users size={15} aria-hidden="true" />
              {table.order.guest_count}</span>
            {table.order.first_sent_at && <span title="Первая отправка"><Clock3 size={15} aria-hidden="true" />
              {timeLabel(table.order.first_sent_at)}</span>}
            <strong>{money(table.order.total_minor)}</strong>
          </span>
        </span>}
      </button>)}
      <div className="floor-entrance">Вход</div>
    </div>
  </div>
}
