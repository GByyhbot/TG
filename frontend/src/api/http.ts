/**
 * 同源 fetch 封装（方案 §2.6 C / §2.5）。
 *
 * 语义照抄 app/static/ui-http.js 的 tgFetch：同源凭证、默认 15s 超时（0 = 不限）、
 * 非 2xx 抛带 status 的中文错误、401 统一文案、按 content-type 自动 json/text。
 *
 * ⚠️ 故意不提供 csrfToken / X-CSRF-Token 头：后端 Python 侧全仓 0 处读取该头，
 *    历史 ui-http.js 里那一行是死代码。管理台写操作必须走
 *    `application/x-www-form-urlencoded` + 表单字段 csrf（批次 2 起）。
 * ⚠️ 图库写接口是另一套保护（_check_write_auth）：会话 Cookie + 同源 Origin +
 *    `X-Requested-With: XMLHttpRequest`，见 src/api/gallery.ts 的 galleryWrite。
 */

export class HttpError extends Error {
  readonly status: number

  constructor(message: string, status: number) {
    super(message)
    this.name = 'HttpError'
    this.status = status
  }
}

export interface HttpOptions {
  method?: string
  headers?: Record<string, string>
  body?: BodyInit | null
  /** 毫秒；0 表示不限时；缺省 15000 */
  timeout?: number
  signal?: AbortSignal
  /** true 时返回文本，不按 content-type 解析 */
  raw?: boolean
  onUnauthorized?: (status: number) => void
}

const DEFAULT_TIMEOUT = 15000

/** 非 2xx 时尽量沿用服务端的 detail（可操作提示都在那里），否则给中文兜底。 */
export function httpMessage(status: number, body: string): string {
  if (status === 401) return '登录已过期，请重新登录'
  let detail = ''
  try {
    const parsed: unknown = JSON.parse(body)
    if (parsed && typeof parsed === 'object') {
      const value = (parsed as Record<string, unknown>).detail
      if (typeof value === 'string') detail = value
    }
  } catch {
    /* HTML 错误页等非 JSON 响应 */
  }
  return detail || `请求失败（HTTP ${status}）`
}

export function buildQuery(params: Record<string, string | number | undefined | null>): string {
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === '') continue
    search.append(key, String(value))
  }
  const text = search.toString()
  return text ? `?${text}` : ''
}

export async function httpRequest<T = unknown>(url: string, opts: HttpOptions = {}): Promise<T> {
  const controller = new AbortController()
  const timeoutMs = opts.timeout ?? DEFAULT_TIMEOUT
  let timedOut = false
  const timer =
    timeoutMs > 0
      ? setTimeout(() => {
          timedOut = true
          controller.abort()
        }, timeoutMs)
      : null

  const external = opts.signal
  const onExternalAbort = (): void => controller.abort()
  if (external) {
    if (external.aborted) controller.abort()
    else external.addEventListener('abort', onExternalAbort)
  }

  try {
    const response = await fetch(url, {
      credentials: 'same-origin',
      method: opts.method ?? 'GET',
      headers: opts.headers,
      body: opts.body ?? undefined,
      signal: controller.signal,
    })

    if (response.status === 401) {
      opts.onUnauthorized?.(response.status)
      throw new HttpError('登录已过期，请重新登录', 401)
    }
    if (!response.ok) {
      const body = await response.text().catch(() => '')
      throw new HttpError(httpMessage(response.status, body), response.status)
    }
    if (opts.raw) return (await response.text()) as T
    const contentType = response.headers.get('content-type') ?? ''
    return (contentType.includes('json') ? await response.json() : await response.text()) as T
  } catch (error) {
    if (error instanceof HttpError) throw error
    if (error instanceof Error && error.name === 'AbortError') {
      // 外部信号（翻页/切分类时的主动 abort）原样抛出，调用方按 AbortError 丢弃；
      // 只有本客户端的超时才翻译成中文提示。
      if (timedOut) throw new HttpError('请求超时，请稍后重试', 0)
      throw error
    }
    throw new HttpError('网络错误，请检查连接', 0)
  } finally {
    if (timer) clearTimeout(timer)
    external?.removeEventListener('abort', onExternalAbort)
  }
}
