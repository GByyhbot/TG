import { ref } from 'vue'

/**
 * 断网提示（ui-motion skill 56：Offline Banner）。
 *   - 浏览器 offline 事件 → 横幅从顶部滑入 300ms（`ease-out`，轻微回弹）；
 *   - 恢复 online → 变绿 250ms，停留约 1s 后 300ms 收起；
 *   - 不压暗页面、不挡操作、不弹系统 alert。
 * 已加载内容保持可读：横幅只在顶部占一条细带，不改变页面布局（fixed）。
 */
export const offlineState = ref<'hidden' | 'offline' | 'recovered'>(
  typeof navigator !== 'undefined' && navigator.onLine === false ? 'offline' : 'hidden',
)

let hideTimer: number | null = null
let bound = false

export function initOfflineBanner(): void {
  if (bound || typeof window === 'undefined') return
  bound = true
  const clear = (): void => {
    if (hideTimer !== null) {
      window.clearTimeout(hideTimer)
      hideTimer = null
    }
  }
  window.addEventListener('offline', () => {
    clear()
    offlineState.value = 'offline'
  })
  window.addEventListener('online', () => {
    if (offlineState.value === 'hidden') return
    clear()
    offlineState.value = 'recovered'
    hideTimer = window.setTimeout(() => {
      offlineState.value = 'hidden'
      hideTimer = null
    }, 1250)
  })
}
