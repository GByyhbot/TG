<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { settleConfirm, useConfirmState } from '../../composables/useConfirm'
import { trapFocus } from '../../composables/useFocusTrap'

/**
 * 统一确认弹窗（DOM / class 与迁移前 ui-dialog.js 逐字一致，样式仍在 ui.css）。
 * Esc / 点遮罩 / 取消 = false；确定 = true；关闭后焦点归还触发元素。
 *
 * 动效按 ui-motion skill 96（确认对话框）：遮罩 200ms 淡入 + 背景 blur 8px；
 * 卡片 scale 0.8→1 `cubic-bezier(.34,1.56,.64,1)` 260ms；
 * 关闭时 scale 0.9 + 淡出（靠 .is-closing 类走 160ms ease-in 再卸载）。
 */
const state = useConfirmState()
const cardRef = ref<HTMLElement | null>(null)
const cancelRef = ref<HTMLButtonElement | null>(null)
const closing = ref(false)

let release: (() => void) | null = null
let lastFocus: HTMLElement | null = null
let closeTimer: number | null = null

function finish(ok: boolean): void {
  if (closing.value) return
  closing.value = true
  closeTimer = window.setTimeout(() => {
    closeTimer = null
    closing.value = false
    if (release) {
      release()
      release = null
    }
    const returnTo = lastFocus
    lastFocus = null
    settleConfirm(ok)
    if (returnTo && document.contains(returnTo)) {
      try {
        returnTo.focus()
      } catch {
        /* 焦点丢失可忽略 */
      }
    }
  }, 170)
}

function onKeydown(event: KeyboardEvent): void {
  if (!state.value.open) return
  if (event.key === 'Escape') {
    event.stopPropagation()
    finish(false)
  }
}

onMounted(() => document.addEventListener('keydown', onKeydown))
onBeforeUnmount(() => {
  document.removeEventListener('keydown', onKeydown)
  if (closeTimer !== null) window.clearTimeout(closeTimer)
  if (release) release()
})

watch(
  () => state.value.open,
  async (open) => {
    if (!open) return
    closing.value = false
    lastFocus = document.activeElement as HTMLElement | null
    await nextTick()
    if (cardRef.value) release = trapFocus(cardRef.value, { restore: false })
    setTimeout(() => {
      try {
        cancelRef.value?.focus()
      } catch {
        /* 元素可能已移除 */
      }
    }, 0)
  },
)
</script>

<template>
  <div
    v-if="state.open"
    id="ui-dialog-root"
    class="ui-dialog-mask"
    :class="{ 'is-closing': closing }"
    @click.self="finish(false)"
  >
    <div
      ref="cardRef"
      class="ui-dialog-card"
      :class="{ 'is-closing': closing }"
      role="dialog"
      aria-modal="true"
      aria-label="确认对话框"
    >
      <p class="ui-dialog-text">{{ state.text }}</p>
      <div class="ui-dialog-actions">
        <button
          ref="cancelRef"
          type="button"
          class="ui-btn ghost ui-dialog-cancel"
          @click="finish(false)"
        >取消</button>
        <button
          type="button"
          class="ui-btn ui-dialog-ok"
          :class="state.danger ? 'danger' : 'primary'"
          @click="finish(true)"
        >{{ state.okText }}</button>
      </div>
    </div>
  </div>
</template>
