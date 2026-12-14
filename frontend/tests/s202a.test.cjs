const assert = require('node:assert/strict')
const { readFileSync } = require('node:fs')
const { join } = require('node:path')
const { test } = require('node:test')
const { setImmediate: nextTurn } = require('node:timers/promises')
const { runInNewContext } = require('node:vm')
const ts = require('typescript')

function load(file, globals, imports = {}) {
  const source = readFileSync(join(__dirname, '../src/target', file), 'utf8')
  const { outputText } = ts.transpileModule(source, {
    compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
  })
  const exports = {}
  runInNewContext(outputText, { exports, require: name => imports[name], ...globals }, { filename: file })
  return exports
}

function deferred() {
  let resolve
  const promise = new Promise(done => { resolve = done })
  return { promise, resolve }
}

const employee = { id: 1, role: 'WAITER', module: 'POS', display_name: 'Employee' }

test('A-01: confirmed logout clears the snapshot before me completes and ignores an earlier poll', async () => {
  let view, effect, timer
  const control = {}
  const react = {
    useState: () => [view, update => { view = update }],
    useRef: () => control,
    useEffect: callback => { effect = callback },
  }
  const oldPoll = deferred()
  const afterLogout = deferred()
  let calls = 0
  let oldSignal
  const api = load('api.ts', {
    AbortSignal,
    fetch(path, { signal }) {
      if (path === '/api/auth/csrf/') return Response.json({ csrf_token: 'test-token' })
      if (path === '/api/auth/logout/') return new Response(null, { status: 204 })
      assert.equal(path, '/api/auth/me/')
      switch (++calls) {
        case 1: return Response.json(employee)
        case 2: oldSignal = signal; return oldPoll.promise
        case 3: return afterLogout.promise.then(() => { throw new TypeError('Connection lost') })
        default: throw new Error('Unexpected poll')
      }
    },
  })
  const { usePolling } = load('usePolling.ts', {
    AbortController, navigator: { onLine: true },
    document: { hidden: false, addEventListener() {}, removeEventListener() {} },
    window: {
      setInterval(callback) { timer = callback },
      clearInterval() {}, addEventListener() {}, removeEventListener() {},
    },
  }, { react, './api': api })
  const render = () => usePolling(api.auth.me)
  render()
  const cleanup = effect()
  try {
    await nextTurn()
    assert.equal(render().snapshot.value.id, employee.id)
    timer()
    const logout = render().during(api.auth.logout, { clearOnSuccess: true })
    await nextTurn()
    assert.equal(calls, 3)
    assert.equal(oldSignal.aborted, true)
    assert.equal(render().snapshot, undefined)
    oldPoll.resolve(Response.json(employee))
    afterLogout.resolve()
    await logout
    assert.equal(render().snapshot, undefined)
    assert.equal(render().error.code, 'network')
  } finally {
    cleanup()
  }
})

test('A-02: changing the employee or module blocks a retry; the original session reuses the same request', async () => {
  const commands = []
  const paths = []
  let session = employee
  const api = load('api.ts', {
    AbortSignal, crypto,
    fetch(path, options) {
      paths.push(path)
      if (path === '/api/auth/csrf/') return Response.json({ csrf_token: 'test-token' })
      if (path === '/api/auth/me/') return Response.json(session)
      commands.push({
        path, method: options.method, body: options.body, key: options.headers['Idempotency-Key'],
        context: options.headers['X-RestoFlow-Command-Context'],
      })
      if (commands.length === 1) throw new TypeError('Response lost')
      return Response.json({ order_id: 1, version: 1 }, { status: 201 })
    },
  })
  const command = api.prepareCommand(employee, 'orders/', 'POST', { channel: 'TAKEAWAY' })
  const send = () => api.sendCommand(command, () => {})
  await assert.rejects(send(), { name: 'Error', message: /Результат команды неизвестен/ })
  assert.deepEqual(paths.splice(0), ['/api/auth/csrf/', '/api/auth/me/', '/api/orders/'])
  for (const otherSession of [{ ...employee, id: 2 }, { ...employee, module: 'Waiter' }]) {
    session = otherSession
    await assert.rejects(send(), { code: 'session_context_changed' })
    assert.deepEqual(paths.splice(0), ['/api/auth/csrf/', '/api/auth/me/'])
  }
  assert.equal(commands.length, 1)
  session = employee
  assert.equal((await send()).order_id, 1)
  assert.deepEqual(commands[0], commands[1])
  assert.equal(commands[1].context, '1:POS')
})
