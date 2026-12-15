import { useState } from 'react'
import type { FormEvent } from 'react'
import { KeyRound, Pencil, UserPlus } from 'lucide-react'
import { Modal, message } from '../../ui'
import type { Role } from '../api'
import { ManagementError, useManagementActions } from './officeCommands'
import type { OfficeCommands } from './officeCommands'
import { OfficeResult, OfficeRows, OfficeTable, useOfficeData } from './officeUI'

type Employee = { id: number; display_name: string; role: Role; is_active: boolean }
type Dialog = { kind: 'create' } | { kind: 'edit' | 'pin' | 'activity'; employee: Employee }
const roles: Record<Role, string> = { ADMIN: 'Администратор', WAITER: 'Официант', COOK: 'Повар' }

export function EmployeeManagement({ commands }: { commands: OfficeCommands }) {
  const result = useOfficeData<Employee[]>('employees/')
  const actions = useManagementActions(commands, result, true)
  const [dialog, setDialog] = useState<Dialog>()
  const formError = commands.error || (result.error ? message(result.error) : '')

  function show(next: Dialog) {
    commands.clearError()
    setDialog(next)
  }

  function close() {
    if (commands.busy) return
    commands.clearError()
    setDialog(undefined)
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!dialog || actions.disabled) return
    const form = event.currentTarget
    const data = new FormData(form)
    const display_name = String(data.get('display_name') ?? '').trim()
    const role = String(data.get('role') ?? '')
    let response: string
    switch (dialog.kind) {
      case 'create': {
        const pin = String(data.get('pin'))
        const pinInput = form.elements.namedItem('pin') as HTMLInputElement
        // Keep the command in memory; the PIN field is empty while the outcome is resolved.
        pinInput.value = ''
        response = await actions.submit('employees/', 'POST', { display_name, role, pin })
        break
      }
      case 'pin': {
        const pin = String(data.get('pin'))
        form.reset()
        response = await actions.submit(`employees/${dialog.employee.id}/pin/`, 'POST', { pin })
        break
      }
      case 'edit': {
        const employee = dialog.employee
        const original: Record<string, string> = {}
        const changes: Record<string, string> = {}
        if (display_name !== employee.display_name) {
          original.display_name = employee.display_name
          changes.display_name = display_name
        }
        if (role !== employee.role) {
          original.role = employee.role
          changes.role = role
        }
        if (!Object.keys(changes).length) return close()
        response = await actions.submit(`employees/${employee.id}/`, 'PATCH', { ...changes, expected: original })
        break
      }
      case 'activity': {
        const employee = dialog.employee
        response = await actions.submit(`employees/${employee.id}/`, 'PATCH', {
          is_active: !employee.is_active,
          expected: { is_active: employee.is_active },
        })
        break
      }
    }
    if (response !== 'failed') setDialog(undefined)
  }

  const employee = dialog && dialog.kind !== 'create' ? dialog.employee : undefined
  const activityTitle = employee?.is_active ? 'Деактивировать' : 'Реактивировать'
  return <>
    {commands.pinReview && <div className="connection office-recovery" role="status">
      <span>Перед новой операцией с PIN проверьте результат предыдущей. Проверьте список или вход с новым PIN.</span>
      <button type="button" className="button" disabled={actions.disabled} onClick={commands.acknowledgePinReview}>
        Результат проверен
      </button>
    </div>}
    <div className="office-management-toolbar">
      <button type="button" className="button primary" disabled={actions.disabled || commands.pinReview}
        onClick={() => show({ kind: 'create' })}>
        <UserPlus size={19} aria-hidden="true" />Добавить сотрудника
      </button>
    </div>
    {actions.feedback}
    {!dialog && <ManagementError error={commands.error} />}
    <div className="panel office-card">
      <OfficeResult result={result}>{employees => <OfficeRows count={employees.length}>
        <OfficeTable label="Сотрудники" headers={['ID', 'Имя', 'Роль', 'Статус', 'Действия']}>
          {employees.map(row => <tr key={row.id}>
            <td>{row.id}</td><td>{row.display_name}</td><td>{roles[row.role]}</td>
            <td>{row.is_active ? 'Активен' : 'Деактивирован'}</td>
            <td><div className="office-management-actions">
              <button type="button" className="button" disabled={actions.disabled} onClick={() => show({ kind: 'edit', employee: row })}>
                <Pencil size={16} aria-hidden="true" />Изменить
              </button>
              <button type="button" className="button" disabled={actions.disabled || commands.pinReview}
                onClick={() => show({ kind: 'pin', employee: row })}>
                <KeyRound size={16} aria-hidden="true" />Сменить PIN
              </button>
              <button type="button" className="button" disabled={actions.disabled} onClick={() => show({ kind: 'activity', employee: row })}>
                {row.is_active ? 'Деактивировать' : 'Реактивировать'}
              </button>
            </div></td>
          </tr>)}
        </OfficeTable>
      </OfficeRows>}</OfficeResult>
    </div>
    {dialog && <Modal title={dialog.kind === 'create' ? 'Новый сотрудник' : dialog.kind === 'pin'
      ? 'Сменить PIN' : dialog.kind === 'activity' ? activityTitle : 'Изменить сотрудника'} close={close}>
      <form className="office-edit-form" autoComplete="off" onSubmit={event => void save(event)}>
        {employee && <p>{employee.display_name}</p>}
        {(dialog.kind === 'create' || dialog.kind === 'edit') && <>
          <label>Имя<input name="display_name" required maxLength={150} defaultValue={employee?.display_name} /></label>
          <label>Роль<select name="role" defaultValue={employee?.role ?? 'WAITER'}>
            {Object.entries(roles).map(([role, name]) => <option key={role} value={role}>{name}</option>)}
          </select></label>
        </>}
        {(dialog.kind === 'create' || dialog.kind === 'pin') && <>
          <label>Новый PIN<input name="pin" type="password" inputMode="numeric" pattern="[0-9]{4}"
            maxLength={4} required autoComplete="new-password" /></label>
          <small>Четыре цифры. Если после перезагрузки результат неизвестен, проверьте список сотрудников
            или вход с новым PIN перед повторной отправкой.</small>
        </>}
        {dialog.kind === 'activity' && <p>{employee?.is_active
          ? 'Сотрудник выйдет из действующих сеансов. Его данные сохранятся в истории.'
          : 'Сотрудник снова сможет войти со своим PIN.'}</p>}
        <ManagementError error={formError} />
        <button type="submit" className="button primary" disabled={actions.disabled}>
          {commands.busy ? 'Отправка…' : dialog.kind === 'activity' ? activityTitle : 'Сохранить'}
        </button>
      </form>
    </Modal>}
  </>
}
