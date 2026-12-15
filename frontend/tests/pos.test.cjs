const assert = require('node:assert/strict')
const { test } = require('node:test')
const { money, parseMinor, quoteLine, verifyBillForPrint } = require('../src/target/orders/model.ts')
const { forgetCommand, rememberCommand, restoreCommand } = require('../src/target/orders/commandJournal.ts')

test('POS parses amounts and percentages as exact hundredths', () => {
  for (const [input, expected] of [['100', 10000], ['1,05', 105], ['2.5', 250], ['0', 0]]) {
    assert.equal(parseMinor(input), expected)
  }
  for (const input of ['', '-1', '1,005', '1e3', '90071992547410']) {
    assert.equal(parseMinor(input), undefined)
  }
  assert.equal(parseMinor('90071992547409,91'), Number.MAX_SAFE_INTEGER)
  assert.equal(money(Number.MAX_SAFE_INTEGER).replace(/\s/g, ''), '90071992547409,91₽')
  assert.equal(money(Number.MAX_SAFE_INTEGER + 1), 'Сумма вне диапазона')
})

test('B-01: an in-flight command survives reload only for its owner and cannot be replaced', () => {
  const saved = new Map()
  const storage = {
    getItem: key => saved.get(key) ?? null,
    setItem: (key, value) => saved.set(key, value),
    removeItem: key => saved.delete(key),
  }
  const context = { id: 7, module: 'POS' }
  const command = {
    context, path: 'orders/19/payment/', method: 'POST', key: '23b4a106-17d0-4e1b-9133-41d12c825e45',
    body: '{"version":8,"expected_total_minor":1200}',
  }
  rememberCommand(storage, command)
  const recovered = restoreCommand(storage, context)
  assert.deepEqual(recovered, command)
  assert.equal(restoreCommand(storage, { ...context, id: 8 }), null)
  assert.equal(restoreCommand(storage, { ...context, module: 'Waiter' }), null)
  assert.throws(() => rememberCommand(storage, { ...command, path: 'orders/', body: '{"channel":"TAKEAWAY"}' }))
  rememberCommand(storage, recovered)
  forgetCommand(storage, recovered)
  assert.equal(restoreCommand(storage, context), null)
})

test('B-02: a refreshed quote checks prices, quantities and availability while preserving draft prices', () => {
  const option = { id: 3, is_available: true, extra_minor: 50, max_quantity: 2 }
  const group = { min_choices: 1, max_choices: 1, options: [option] }
  const item = { variants: [{ id: 2, is_orderable: true, price_minor: 500, modifier_groups: [group] }] }
  const input = { variant_id: 2, quantity: 2, modifiers: [{ id: 3, quantity: 2 }] }
  assert.deepEqual(quoteLine(item, input), { valid: true, unit: 600, total: 1200, prices: [500, 50] })
  option.extra_minor = 80
  assert.equal(quoteLine(item, input).total, 1320)
  assert.equal(quoteLine(item, input, {
    variant_id: 2, base_price_minor: 450, modifiers: [{ modifier_id: 3, quantity: 2, extra_minor: 50 }],
  }).total, 1100)
  option.max_quantity = 1
  assert.equal(quoteLine(item, input).valid, false)
  option.max_quantity = 2
  option.is_available = false
  assert.equal(quoteLine(item, input).valid, false)
  assert.equal(quoteLine(item, input, {
    variant_id: 2, base_price_minor: 450, modifiers: [{ modifier_id: 3, quantity: 2, extra_minor: 50 }],
  }).valid, false)
})

test('B-03: a bill can be printed only after a successful read of the preview version', async () => {
  const preview = { order_id: 19, version: 8 }
  assert.equal(await verifyBillForPrint(preview, async () => ({ ...preview })), true)
  assert.equal(await verifyBillForPrint(preview, async () => ({ ...preview, version: 9 })), false)
  await assert.rejects(verifyBillForPrint(preview, async () => { throw new Error('bill revoked') }), /revoked/)
  await assert.rejects(verifyBillForPrint(preview, async () => { throw new Error('offline') }), /offline/)
})
