/**
 * 签名图片地址与加载恢复（对应 app/static/gallery.js 的 mediaUrl / setImageSource /
 * waitForImage / mediaDelay / recoverImage）。
 *
 * 后端给的是 15 分钟过期的签名地址（app/webapi.py::_signed_media_url），长时间停留在
 * 页面上的卡片会「到期失败」而不是「永久失败」，所以失败后必须按退避重试并刷新签名。
 */

export const MEDIA_RETRY_BASE_MS = 2000
export const MEDIA_RETRY_LIMIT = 2

const tokens = new WeakMap<HTMLImageElement, number>()

export function mediaToken(img: HTMLImageElement): number {
  return tokens.get(img) ?? 0
}

/** 相对化到当前文档（签名串保留在 query 里），避免把 origin 带进缓存键。 */
export function mediaUrl(value: string | null | undefined): string {
  if (!value) return ''
  try {
    const u = new URL(value, location.href)
    return u.pathname + u.search + u.hash
  } catch {
    return value
  }
}

export function setImageSource(img: HTMLImageElement, src: string): number {
  const token = mediaToken(img) + 1
  tokens.set(img, token)
  img.src = mediaUrl(src)
  return token
}

/** 指数退避 + ±25% 抖动，避免一批卡片同时过期时齐刷刷重试。 */
export function mediaDelay(attempt: number): number {
  return Math.round(MEDIA_RETRY_BASE_MS * Math.pow(2, attempt) * (0.75 + Math.random() * 0.5))
}

type LoadHandler = (() => void) | null

/**
 * 等待当前 token 的加载结果；期间临时接管 onload/onerror，结束后原样还回去
 * （成功时补调一次原有的 onload，保证卡片状态与正常加载一致）。
 */
export function waitForImage(img: HTMLImageElement, token: number): Promise<boolean> {
  return new Promise((resolve) => {
    const previousLoad = img.onload as LoadHandler
    const previousError = img.onerror as LoadHandler
    let done = false
    function finish(ok: boolean): void {
      if (done) return
      done = true
      img.onload = previousLoad as HTMLImageElement['onload']
      img.onerror = previousError as HTMLImageElement['onerror']
      if (ok && previousLoad) previousLoad()
      resolve(ok)
    }
    img.onload = () => {
      if (token === mediaToken(img)) finish(true)
    }
    img.onerror = () => {
      if (token === mediaToken(img)) finish(false)
    }
  })
}

export function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms))
}
