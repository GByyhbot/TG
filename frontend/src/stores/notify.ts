import { defineStore } from 'pinia'
import { ref } from 'vue'
import { notify, type ToastKind } from '../composables/useToast'

/**
 * 控制台全局提示队列：统一通过 useToast 的 notify()（同一套 toast 渲染）。
 * 页面里的成功/失败反馈走这里，不弹系统 alert、不压暗整页。
 */
export const useNotifyStore = defineStore('admin-notify', () => {
  const lastMessage = ref('')

  function ok(message: string): void {
    lastMessage.value = message
    notify(message, 'success')
  }

  function error(message: string): void {
    lastMessage.value = message
    notify(message || '操作失败', 'error')
  }

  function info(message: string): void {
    lastMessage.value = message
    notify(message, 'info')
  }

  function raw(message: string, kind: ToastKind = 'info'): void {
    notify(message, kind)
  }

  return { lastMessage, ok, error, info, raw }
})
