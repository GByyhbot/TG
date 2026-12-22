import { ref } from 'vue'

/**
 * 确认对话框（对应 app/static/ui-dialog.js 的 uiConfirm；DOM 结构与 class 1:1）。
 * 串行语义一致：新弹窗顶掉旧窗时，旧窗按「取消」结算。
 */

export interface ConfirmOptions {
  danger?: boolean
  okText?: string
}

export interface ConfirmState {
  open: boolean
  text: string
  okText: string
  danger: boolean
}

const state = ref<ConfirmState>({ open: false, text: '', okText: '确定', danger: false })
let resolver: ((value: boolean) => void) | null = null

export function useConfirmState(): typeof state {
  return state
}

export function confirmDialog(text: string, opts: ConfirmOptions = {}): Promise<boolean> {
  if (resolver) {
    const previous = resolver
    resolver = null
    previous(false)
  }
  state.value = {
    open: true,
    text: String(text ?? ''),
    okText: opts.okText || '确定',
    danger: !!opts.danger,
  }
  return new Promise<boolean>((resolve) => {
    resolver = resolve
  })
}

/** 危险操作确认（danger 口径，按钮红色）。 */
export function confirmDanger(text: string, okText = '确认'): Promise<boolean> {
  return confirmDialog(text, { danger: true, okText })
}

/** 结算当前对话框（确定 true / 取消·Esc·遮罩 false）。 */
export function settleConfirm(ok: boolean): void {
  const resolve = resolver
  resolver = null
  state.value = { ...state.value, open: false }
  if (resolve) resolve(ok)
}
