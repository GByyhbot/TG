import { ref } from 'vue'

/**
 * 轻提示（对应 app/static/gallery.js 的 notify）：
 * success / error / info 三种；停留 3000ms 后加 .out，再 300ms 移除。
 * 盒子 #toastBox 必须在 <main> 之外（弹层打开时 main 会被设 inert）。
 * 连续同一文案原地刷新（不叠一堆横幅），最多保留 3 条。
 */

export type ToastKind = 'info' | 'success' | 'error'

export interface Toast {
  id: number
  message: string
  kind: ToastKind
  out: boolean
}

const toasts = ref<Toast[]>([])
let nextId = 1

export function useToasts(): { toasts: typeof toasts } {
  return { toasts }
}

export function notify(message: string, kind: ToastKind = 'info'): void {
  const text = String(message ?? '')
  const existing = toasts.value.find((t) => t.message === text && !t.out)
  if (existing) {
    existing.kind = kind
    return
  }
  const id = nextId++
  toasts.value.push({ id, message: text, kind, out: false })
  if (toasts.value.length > 3) toasts.value.shift()
  setTimeout(() => {
    const item = toasts.value.find((t) => t.id === id)
    if (item) item.out = true
    setTimeout(() => {
      toasts.value = toasts.value.filter((t) => t.id !== id)
    }, 300)
  }, 3000)
}
