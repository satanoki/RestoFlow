const assert = require('node:assert/strict')
const { test } = require('node:test')
const { salesCsvHref, confirmOfficeSale } = require('../src/target/office/model.ts')

test('E1-01: CSV keeps the displayed Moscow dates until the next report arrives', () => {
  const atMidnight = new Date('2026-12-15T21:00:00Z')
  const nextDay = new Intl.DateTimeFormat('sv-SE', {
    timeZone: 'Europe/Moscow', dateStyle: 'short',
  }).format(atMidnight)
  const displayed = { start: '2026-12-15', end: '2026-12-15' }
  assert.equal(nextDay, '2026-12-16')
  assert.equal(salesCsvHref(displayed), '/api/reports/sales/csv/?start=2026-12-15&end=2026-12-15')
  assert.equal(salesCsvHref({ start: nextDay, end: nextDay }), '/api/reports/sales/csv/?start=2026-12-16&end=2026-12-16')
})

test('E1-02: Office confirms the sale only for the current administrator in the original session context', async () => {
  const receipt = { order_id: 7, version: 5 }
  const loadSale = async () => receipt
  const original = { id: 1, module: 'Office', role: 'ADMIN' }
  assert.equal(await confirmOfficeSale(original.id, loadSale, async () => original), receipt)
  for (const changed of [{ id: 2 }, { module: 'POS' }, { role: 'WAITER' }]) {
    assert.equal(await confirmOfficeSale(original.id, loadSale, async () => ({ ...original, ...changed })), undefined)
  }
  const revoked = new Error('401')
  await assert.rejects(confirmOfficeSale(original.id, async () => { throw revoked }, async () => original), revoked)
  let releaseSale
  const pendingSale = new Promise(resolve => { releaseSale = resolve })
  let sessionActive = true
  const pendingPrint = confirmOfficeSale(original.id, () => pendingSale, async () => {
    if (!sessionActive) throw revoked
    return original
  })
  sessionActive = false
  releaseSale(receipt)
  await assert.rejects(pendingPrint, revoked)
})
