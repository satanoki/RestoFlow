const assert = require('node:assert/strict')
const { test } = require('node:test')
const { forgetCommand, rememberCommand, restoreCommand } = require('../src/target/orders/commandJournal.ts')
const { menuEditFields } = require('../src/target/office/editSnapshot.ts')

const owner = { id: 12, module: 'Office' }
const storageKey = 'restoflow.pending.12.Office'
const request = (path, method, fields) => ({
  context: owner, path, method, key: '23b4a106-17d0-4e1b-9133-41d12c825e45',
  body: fields === undefined ? undefined : JSON.stringify(fields),
})
function journalStorage() {
  const saved = new Map()
  return {
    getItem: key => saved.get(key) ?? null,
    setItem: (key, value) => saved.set(key, value),
    removeItem: key => saved.delete(key),
  }
}

test('Office restores original commands for catalog, availability and public employee changes', () => {
  const storage = journalStorage()
  const commands = [
    request('menu/groups/', 'POST', { name: 'Дополнения', options: [{ name: 'Добавка', extra_minor: 10 }] }),
    request('menu/variants/5/', 'PUT', { name: 'Малый', price_minor: 12550 }),
    request('menu/categories/8/', 'DELETE'),
    request('menu/modifiers/9/availability/', 'POST', { is_available: false }),
    request('employees/7/', 'PATCH', { is_active: false }),
  ]
  for (const command of commands) {
    rememberCommand(storage, command)
    const restored = restoreCommand(storage, owner)
    assert.deepEqual(restored, JSON.parse(JSON.stringify(command)))
    assert.equal(restored.body, command.body)
    assert.equal(restoreCommand(storage, { ...owner, id: 13 }), null)
    assert.equal(restoreCommand(storage, { ...owner, module: 'Kitchen' }), null)
    forgetCommand(storage, restored)
    assert.equal(storage.getItem(storageKey), null)
  }
})

test('Office refuses to write or restore PIN commands and routes outside its journal', () => {
  const storage = journalStorage()
  const rejected = [
    request('employees/', 'POST', { display_name: 'Демо', role: 'COOK', pin: '0123' }),
    request('employees/7/pin/', 'POST', { pin: '0123' }),
    request('employees/7/', 'PATCH', { pin: '0123' }),
    request('menu/groups/', 'POST', { options: [{ PIN: '0123' }] }),
    request('menu/items/1/availability/?id=2', 'POST', { is_available: false }),
    request('menu/categories/2/availability/', 'POST', { is_available: false }),
    request('orders/1/payment/', 'POST', { version: 1 }),
    request('menu/variants/5/', 'PATCH', { name: 'Средний' }),
  ]
  for (const command of rejected) {
    assert.throws(() => rememberCommand(storage, command))
    assert.equal(storage.getItem(storageKey), null)
    storage.setItem(storageKey, JSON.stringify(command))
    assert.equal(restoreCommand(storage, owner), null)
    storage.removeItem(storageKey)
  }
})

test('E2-01: an Office PUT keeps the opened menu fields in its retry payload', () => {
  const variant = { id: 8, name: 'Порция', price_minor: 12500, is_available: true, modifier_groups: [] }
  const item = { id: 6, name: 'Блюдо', variants: [variant] }
  const category = { id: 4, name: 'Категория', sort_order: 2, items: [item] }
  const expected = menuEditFields([category], 'variants', variant.id)
  variant.is_available = false
  variant.name = 'Новое название'
  assert.deepEqual(expected, { name: 'Порция', price_minor: 12500 })
  const storage = journalStorage()
  rememberCommand(storage, request('menu/variants/8/', 'PUT', { ...expected, price_minor: 13700, expected }))
  assert.deepEqual(JSON.parse(restoreCommand(storage, owner).body), { name: 'Порция', price_minor: 13700, expected })
  assert.deepEqual(menuEditFields([category], 'items', item.id), { name: 'Блюдо', category_id: 4 })
})

test('E2-01: the journal keeps the employee PATCH condition and rejects a PIN inside it', () => {
  const storage = journalStorage()
  const fields = { role: 'COOK', expected: { role: 'WAITER' } }
  const command = request('employees/7/', 'PATCH', fields)
  rememberCommand(storage, command)
  assert.deepEqual(restoreCommand(storage, owner), command)
  forgetCommand(storage, command)
  assert.throws(() => rememberCommand(storage, request('employees/7/', 'PATCH', {
    role: 'COOK', expected: { pin: '0123' },
  })))
})
