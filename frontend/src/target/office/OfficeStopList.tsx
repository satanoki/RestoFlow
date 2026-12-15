import { KitchenStopList } from '../kitchen/KitchenStopList'
import type { KitchenCategory } from '../kitchen/KitchenStopList'
import { ManagementError, useManagementActions } from './officeCommands'
import type { OfficeCommands } from './officeCommands'
import { OfficeResult, useOfficeData } from './officeUI'

export function OfficeStopList({ commands }: { commands: OfficeCommands }) {
  const result = useOfficeData<KitchenCategory[]>('menu/')
  const actions = useManagementActions(commands, result)
  return <>
    {actions.feedback}
    <ManagementError error={commands.error} />
    <OfficeResult result={result}>{items => <KitchenStopList categories={items} disabled={actions.disabled}
      change={(resource, id, available) => void actions.submit(`menu/${resource}/${id}/availability/`, 'POST',
        { is_available: available })} />}</OfficeResult>
  </>
}
