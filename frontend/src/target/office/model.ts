import type { Session } from '../api'
import type { Sale } from '../orders/model'

export function salesCsvHref({ start, end }: { start: string; end: string }) {
  return `/api/reports/sales/csv/?${new URLSearchParams({ start, end })}`
}

export async function confirmOfficeSale(
  employeeId: number, loadSale: () => Promise<Sale>, loadSession: () => Promise<Session>,
) {
  const sale = await loadSale()
  const session = await loadSession()
  if (session.id === employeeId && session.module === 'Office' && session.role === 'ADMIN') return sale
}
