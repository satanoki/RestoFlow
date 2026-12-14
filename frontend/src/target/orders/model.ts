import type { OrderCommandResult } from '../api'

export type Channel = 'DINE_IN' | 'TAKEAWAY'
export type TableStatus = 'FREE' | 'TAKING_ORDER' | 'SENT' | 'BILL_REQUESTED'
export type OrderState = 'OPEN' | 'CLOSED' | 'CANCELLED'
export type LineState = 'DRAFT' | 'QUEUED' | 'READY' | 'SERVED' | 'CANCELLED'
export type Course = 0 | 1 | 2 | 3
export type Guest = number | null
export type Waiter = { id: number; display_name: string }

export type FloorTable = {
  id: number; label: string; grid_col: number; grid_row: number; status: TableStatus;
  order: null | {
    id: number; version: number; responsible_id: number; responsible_name: string;
    guest_count: number; total_minor: number; first_sent_at: string | null;
  };
}

export type OrderSummary = {
  id: number; channel: Channel; table_id: number | null; created_by_id: number; version: number;
  responsible_id: number | null; responsible_name: string | null; state: OrderState;
}

type ModifierSnapshot = { group_name: string; modifier_name: string; quantity: number; extra_minor: number }
export type DocumentLine = {
  item_name: string; variant_name: string; quantity: number; base_price_minor: number;
  line_total_minor: number; modifiers: ModifierSnapshot[];
}
export type OrderLine = Omit<DocumentLine, 'modifiers'> & {
  line_no: number; variant_id: number; guest_no: Guest; batch_no: number | null; course_no: Course;
  state: LineState; comment: string; sent_at: string | null; course_released_at: string | null;
  timer_minutes: number | null; modifiers: (ModifierSnapshot & { modifier_id: number })[];
}
type Section = { guest_no: Guest; subtotal_minor: number }
type Totals = { subtotal_minor: number; discount_bp: number; total_minor: number }
export type Order = OrderSummary & Totals & {
  bill_requested_at: string | null; guests: number[]; sections: Section[]; lines: OrderLine[];
}

export type Bill = Totals & {
  order_id: number; version: number; responsible_name: string | null;
  sections: (Section & { lines: DocumentLine[] })[];
}
export async function verifyBillForPrint(preview: Bill, getCurrent: () => Promise<Bill>) {
  const current = await getCurrent()
  return current.order_id === preview.order_id && current.version === preview.version
}
export type PaymentMethod = 'CASH' | 'CASHLESS' | 'MIXED'
export type PaymentInput = {
  expected_total_minor: number; method: PaymentMethod | null; cash_minor: number;
  card_minor: number; cash_received_minor: number;
}
export type Sale = Bill & {
  closed_at: string;
  payment: null | Omit<PaymentInput, 'expected_total_minor' | 'method'> & {
    method: PaymentMethod; change_minor: number; paid_at: string;
  };
}
export type CloseResult = OrderCommandResult & { total_minor: number; change_minor: number; state: 'CLOSED'; sale: Sale }
export type BatchResult = OrderCommandResult & { batch_no: number; line_nos: number[] }

export type MenuOption = { id: number; name: string; is_available: boolean; extra_minor: number; max_quantity: number }
export type MenuGroup = { id: number; name: string; min_choices: number; max_choices: number; options: MenuOption[] }
export type MenuVariant = {
  id: number; name: string; is_available: boolean; is_orderable: boolean;
  price_minor: number; modifier_groups: MenuGroup[];
}
export type MenuItem = { id: number; name: string; is_available: boolean; is_orderable: boolean; variants: MenuVariant[] }
export type MenuCategory = { id: number; name: string; sort_order: number; items: MenuItem[] }
export type LineInput = {
  variant_id: number; guest_no: Guest; quantity: number; course_no: Course;
  comment: string; modifiers: { id: number; quantity: number }[];
}

export function quoteLine(item: MenuItem | null, input: LineInput, line?: OrderLine) {
  const variant = item?.variants.find(candidate => candidate.id === input.variant_id)
  const original = line?.variant_id === input.variant_id ? line : undefined
  const groups = variant?.modifier_groups ?? []
  const options = groups.flatMap(group => group.options)
  const validGroups = groups.every(group => {
    const count = input.modifiers.filter(choice => group.options.some(option => option.id === choice.id)).length
    return count >= group.min_choices && count <= group.max_choices
  })
  const selectionValid = !!variant?.is_orderable && validGroups &&
    input.modifiers.every(choice => options.some(option => option.id === choice.id && option.is_available &&
      Number.isInteger(choice.quantity) && choice.quantity > 0 && choice.quantity <= option.max_quantity))
  const prices = [
    original?.base_price_minor ?? variant?.price_minor ?? 0,
    ...input.modifiers.map(choice => original?.modifiers.find(option => option.modifier_id === choice.id)?.extra_minor ??
      options.find(option => option.id === choice.id)?.extra_minor ?? 0),
  ]
  const unit = input.modifiers.reduce((sum, choice, index) => sum + prices[index + 1] * choice.quantity, prices[0])
  const total = unit * input.quantity
  const valid = selectionValid && Number.isInteger(input.quantity) && input.quantity > 0 && input.quantity <= 2147483647 &&
    Number.isSafeInteger(unit) && Number.isSafeInteger(total)
  return { valid, prices, unit, total }
}

export const courseNames = ['Сразу', '1-й курс', '2-й курс', '3-й курс'] as const
export const guestName = (guest: Guest) => guest === null ? 'Общее' : `Гость ${guest}`
export const lineName = (line: Pick<DocumentLine, 'item_name' | 'variant_name'>) =>
  line.variant_name ? `${line.item_name} · ${line.variant_name}` : line.item_name

const clock = new Intl.DateTimeFormat('ru-RU', { hour: '2-digit', minute: '2-digit', timeZone: 'Europe/Moscow' })
export const timeLabel = (iso: string) => clock.format(new Date(iso))

const rubles = new Intl.NumberFormat('ru-RU')
export function money(value: number) {
  if (!Number.isSafeInteger(value)) return 'Сумма вне диапазона'
  const minor = BigInt(Math.abs(value))
  const fraction = minor % 100n
  return `${value < 0 ? '−' : ''}${rubles.format(minor / 100n)}${fraction ? ',' + String(fraction).padStart(2, '0') : ''} ₽`
}

export function parseMinor(value: string) {
  const parts = /^([0-9]+)(?:[,.]([0-9]{0,2}))?$/.exec(value.trim())
  if (!parts) return undefined
  const minor = Number(parts[1] + (parts[2] ?? '').padEnd(2, '0'))
  return Number.isSafeInteger(minor) ? minor : undefined
}
