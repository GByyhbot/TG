import { ref, type Ref } from 'vue'

/**
 * 受管轮询（对应 app/static/ui-http.js 的 tgPolling）：
 *   - 文档隐藏时暂停、可见时恢复（visibilitychange）；
 *   - fn 抛 401 立即停止；
 *   - 连续失败通过 onError(err, failures) 回调，恢复时 onRecovered()。
 * 只用 setTimeout 链，不用 interval 自增（轮询治理口径）。
 */
export interface PollingOptions {
  onError?: (err: unknown, failures: number) => void
  onRecovered?: () => void
}

export interface Poller {
  stop: () => void
  restart: () => void
  running: Ref<boolean>
  failures: Ref<number>
}

export function usePolling(fn: () => Promise<unknown>, intervalMs: number, opts: PollingOptions = {}): Poller {
  let timer: number | null = null
  let stopped = false
  let failures = 0
  const running = ref(false)
  const failuresRef = ref(0)

  function clear(): void {
    if (timer !== null) {
      window.clearTimeout(timer)
      timer = null
    }
  }

  async function tick(): Promise<void> {
    if (stopped || document.hidden) return
    running.value = true
    try {
      await fn()
      const recovered = failures > 0
      failures = 0
      failuresRef.value = 0
      if (recovered) opts.onRecovered?.()
    } catch (error) {
      const status = (error as { status?: number } | null)?.status
      if (status === 401) {
        stop()
        return
      }
      failures += 1
      failuresRef.value = failures
      opts.onError?.(error, failures)
    } finally {
      running.value = false
    }
    schedule()
  }

  function schedule(): void {
    if (stopped || document.hidden) return
    clear()
    timer = window.setTimeout(() => {
      timer = null
      void tick()
    }, intervalMs)
  }

  function start(): void {
    if (stopped || timer !== null) return
    void tick()
  }

  function stop(): void {
    stopped = true
    running.value = false
    clear()
    document.removeEventListener('visibilitychange', onVisibility)
  }

  function onVisibility(): void {
    if (document.hidden) {
      clear()
    } else if (!stopped) {
      void tick()
    }
  }

  document.addEventListener('visibilitychange', onVisibility)
  start()

  return {
    stop,
    restart(): void {
      if (!stopped) return
      stopped = false
      failures = 0
      failuresRef.value = 0
      document.addEventListener('visibilitychange', onVisibility)
      start()
    },
    running,
    failures: failuresRef,
  }
}
