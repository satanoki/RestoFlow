const assert = require('node:assert/strict')
const { test } = require('node:test')
const { forgetCommand, rememberCommand, restoreCommand } = require('../src/target/orders/commandJournal.ts')

test('Kitchen restores only its own ready and stop-list commands with the original payload', () => {
  const saved = new Map()
  const storage = {
    getItem: key => saved.get(key) ?? null,
    setItem: (key, value) => saved.set(key, value),
    removeItem: key => saved.delete(key),
  }
  const context = { id: 7, module: 'Kitchen' }
  const original = {
    context, method: 'POST', key: '23b4a106-17d0-4e1b-9133-41d12c825e45',
  }
  for (const [path, body] of [
    ['orders/19/lines/2/ready/', '{"version":8}'],
    ['orders/19/batches/1/ready/', '{"line_nos":[2,4],"version":8}'],
    ...['items', 'variants', 'modifiers'].map(resource => [`menu/${resource}/5/availability/`, '{"is_available":false}']),
  ]) {
    const command = { ...original, path, body }
    rememberCommand(storage, command)
    const recovered = restoreCommand(storage, context)
    assert.deepEqual(recovered, command)
    assert.equal(restoreCommand(storage, { ...context, id: 8 }), null)
    assert.equal(restoreCommand(storage, { ...context, module: 'Office' }), null)
    forgetCommand(storage, recovered)
    assert.equal(restoreCommand(storage, context), null)
  }
  for (const [path, method] of [
    ['orders/19/payment/', 'POST'],
    ['orders/19/batches/1/ready/?version=8', 'POST'],
    ['menu/items/5/availability/', 'PATCH'],
    ['menu/categories/5/availability/', 'POST'],
  ]) {
    saved.set('restoflow.pending.7.Kitchen', JSON.stringify({ ...original, path, method }))
    assert.equal(restoreCommand(storage, context), null)
  }
})
