import { useState } from 'react'
import { Failure, Modal } from '../../ui'
import { money, parseMinor } from '../orders/model'
import type { Bill, PaymentInput, PaymentMethod } from '../orders/model'
import { paymentNames } from './Documents'

export function Payment({ bill, busy, error, close, pay }: {
  bill: Bill; busy: boolean; error?: string; close: () => void; pay: (input: PaymentInput) => void;
}) {
  const [method, setMethod] = useState<PaymentMethod>('CASH')
  const [cashPart, setCashPart] = useState('')
  const [given, setGiven] = useState('')
  const total = bill.total_minor
  const cash = total === 0 || method === 'CASHLESS' ? 0 : method === 'CASH' ? total : parseMinor(cashPart)
  const received = total === 0 || method === 'CASHLESS' ? 0 : parseMinor(given)
  const card = cash === undefined ? undefined : total - cash
  const valid = Number.isSafeInteger(total) && cash !== undefined && received !== undefined && card !== undefined &&
    received >= cash && (total === 0 || method !== 'MIXED' || (cash > 0 && card > 0))

  return <Modal title="Оплата заказа" close={close}>
    <form className="pos-form" onSubmit={event => {
      event.preventDefault()
      if (!valid || busy) return
      pay({ expected_total_minor: total, method: total === 0 ? null : method,
        cash_minor: cash, card_minor: card, cash_received_minor: received })
    }}>
      <div className="order-total"><span>К оплате</span><strong>{money(total)}</strong></div>
      {total > 0 && <>
        <div className="option-grid" role="group" aria-label="Способ оплаты">
          {(['CASH', 'CASHLESS', 'MIXED'] as const).map(value => <button key={value} type="button" className="button"
            aria-pressed={method === value} onClick={() => setMethod(value)}>{paymentNames[value]}</button>)}
        </div>
        {method === 'MIXED' && <label>Часть наличными, ₽
          <input inputMode="decimal" value={cashPart} onChange={event => setCashPart(event.target.value)} />
        </label>}
        {method === 'MIXED' && card !== undefined && card > 0 && <p>Остаток картой <strong>{money(card)}</strong></p>}
        {method !== 'CASHLESS' && <label>Получено наличными, ₽
          <input inputMode="decimal" value={given} onChange={event => setGiven(event.target.value)} />
        </label>}
        {method !== 'CASHLESS' && valid && <p>Сдача <strong>{money(received - cash)}</strong></p>}
      </>}
      {error && <Failure text={error} />}
      <div className="form-actions"><button type="submit" className="button primary" disabled={!valid || busy}>
        {total ? 'Принять оплату' : 'Закрыть заказ'}
      </button></div>
    </form>
  </Modal>
}
