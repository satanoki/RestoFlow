export type Module = 'POS' | 'Waiter' | 'Kitchen' | 'Office'
export type Role = 'WAITER' | 'COOK' | 'ADMIN'
export type Session = { id: number; display_name: string; role: Role; module: Module }
type CommandContext = Readonly<Pick<Session, 'id' | 'module'>>
export type OrderVersion = { version: number }
export type OrderCommandResult = OrderVersion & { order_id: number }

type ApiFailure = { code?: string; detail?: string; fields?: Record<string, unknown> }
type Method = 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
type ApiPath = `${string}/` | `${string}/?${string}`

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly code: string,
    message: string,
    public readonly fields?: Record<string, unknown>,
    public readonly retryAfter?: number,
  ) {
    super(message)
  }
}

export class CommandOutcomeUnknown extends Error {
  constructor(cause: ApiError) {
    super('Результат команды неизвестен. Обновите данные. Для повтора используйте исходную команду.', { cause })
  }
}

const errorMessages: Partial<Record<number, string>> = {
  400: 'Проверьте заполненные поля.',
  401: 'Сеанс завершён. Войдите снова.',
  403: 'Действие недоступно в этом модуле или для вашей роли.',
  404: 'Объект не найден или недоступен.',
  409: 'Состояние изменилось. Проверьте обновлённые данные перед повтором.',
  429: 'Слишком много попыток входа. Повторите позже.',
}

function containsUnsafeMoney(value: unknown): boolean {
  if (Array.isArray(value)) return value.some(containsUnsafeMoney)
  return value !== null && typeof value === 'object' && Object.entries(value).some(([field, amount]) =>
    field.endsWith('_minor') && typeof amount === 'number' && !Number.isSafeInteger(amount) ||
    containsUnsafeMoney(amount))
}

async function request<T>(path: ApiPath, options: {
  method?: Method; body?: string; headers?: Record<string, string>; signal?: AbortSignal
} = {}): Promise<T> {
  const { method = 'GET', body, headers, signal } = options
  const timeout = AbortSignal.timeout(6000)
  const requestSignal = signal ? AbortSignal.any([signal, timeout]) : timeout
  const networkError = () => new ApiError(0, 'network', 'Нет связи с сервером. Проверьте подключение.')
  let response: Response
  try {
    response = await fetch('/api/' + path, {
      method, body, signal: requestSignal, headers: { Accept: 'application/json', ...headers },
      credentials: 'same-origin', cache: 'no-store', redirect: 'error',
    })
  } catch (error) {
    if (signal?.aborted) throw error
    throw networkError()
  }
  if (response.status === 204) return undefined as T
  const data = await response.json().catch(() => undefined)
  if (signal?.aborted) throw signal.reason
  if (timeout.aborted) throw networkError()
  if (response.ok && data !== undefined) {
    if (containsUnsafeMoney(data)) {
      throw new ApiError(response.status, 'unsafe_money', 'Сервер вернул денежную сумму вне допустимого диапазона.')
    }
    return data as T
  }

  const failure = data as ApiFailure | undefined
  const code = failure?.code ?? 'unexpected_response'
  const retryHeader = response.headers.get('Retry-After')
  const retryAfter = retryHeader !== null && /^\d+$/.test(retryHeader) ? Number(retryHeader) : undefined
  let message = errorMessages[response.status] ?? 'Сервер не смог обработать запрос.'
  if (code === 'csrf_failed' || (response.status === 403 && failure?.detail?.startsWith('CSRF Failed:'))) {
    message = 'Сеанс проверки безопасности изменился. Повторите действие.'
  } else if (code === 'invalid_credentials') {
    message = 'Не удалось войти с указанными данными.'
  } else if (response.status === 429 && retryAfter !== undefined) {
    message = `Слишком много попыток входа. Повторите через ${retryAfter} с.`
  } else if (code === 'session_context_changed') {
    message = 'Рабочая сессия изменилась. Команда не выполнена.'
  } else if (response.status === 409 && failure?.detail) {
    message = `${failure.detail} Проверьте обновлённые данные перед повтором.`
  }
  throw new ApiError(response.status, code, message, failure?.fields, retryAfter)
}

async function csrf(): Promise<string> {
  const { csrf_token } = await request<{ csrf_token: string }>('auth/csrf/')
  return csrf_token
}

// Fetch the current token before each write. Another tab may have rotated the cookie.
async function write<T>(
  path: ApiPath, method: Exclude<Method, 'GET'>, body?: string,
  command?: { key: string; context: CommandContext; beforeSend: () => void },
): Promise<T> {
  const headers: Record<string, string> = { 'X-CSRFToken': await csrf() }
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (command) {
    const current = await auth.me()
    if (current.id !== command.context.id || current.module !== command.context.module) {
      throw new ApiError(409, 'session_context_changed', 'Рабочая сессия изменилась. Команда не отправлена.')
    }
    headers['Idempotency-Key'] = command.key
    // The server checks the context of the write itself, even if the cookie changed after /me/.
    headers['X-RestoFlow-Command-Context'] = `${command.context.id}:${command.context.module}`
    command.beforeSend()
  }
  try {
    return await request<T>(path, { method, body, headers })
  } catch (error) {
    if (command && error instanceof ApiError && (error.status === 0 || error.status >= 500 || error.status < 300)) {
      throw new CommandOutcomeUnknown(error)
    }
    throw error
  }
}

export const auth = {
  me: (signal?: AbortSignal) => request<Session>('auth/me/', { signal }),
  async login(pin: string, module: Module): Promise<void> {
    await write<Session>('auth/login/', 'POST', JSON.stringify({ pin, module }))
    await csrf()
  },
  logout: () => write<void>('auth/logout/', 'POST'),
}

export function read<T>(path: ApiPath, signal?: AbortSignal): Promise<T> {
  return request<T>(path, { signal })
}

type Command = Readonly<{
  context: CommandContext;
  path: ApiPath;
  method: Exclude<Method, 'GET'>;
  body?: string;
  key: string;
}>

export function prepareCommand(
  context: CommandContext, path: `${string}/`, method: Command['method'], fields?: Record<string, unknown>,
  order?: { snapshot: OrderVersion; sendVersion: 'body' | 'query' },
): Command {
  const version = order?.snapshot.version
  return Object.freeze({
    context: Object.freeze({ id: context.id, module: context.module }),
    method,
    path: order?.sendVersion === 'query' ? `${path}?version=${version}` : path,
    body: order?.sendVersion === 'body' ? JSON.stringify({ ...fields, version })
      : fields === undefined ? undefined : JSON.stringify(fields),
    key: crypto.randomUUID(),
  })
}

export function sendCommand<T>(command: Command, beforeSend: () => void): Promise<T> {
  return write<T>(command.path, command.method, command.body, { ...command, beforeSend })
}
