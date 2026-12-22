<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue'

/**
 * 复制按钮（ui-motion skill 40 · Copy → Copied）。
 *   - 原地变化：复制图标缩小淡出，对勾从 0.6 倍弹到原大并沿描边画出（stroke-dashoffset）；
 *   - 文字「复制」上滚换成「已复制」并变绿；
 *   - 约 2 秒后自己换回；真的写剪贴板，失败给错误态（文案「复制失败」）。
 */
const props = withDefaults(defineProps<{ text: string; label?: string }>(), { label: '复制' })

type State = 'idle' | 'copied' | 'error'
const state = ref<State>('idle')
let timer: number | null = null

async function copy(): Promise<void> {
  if (timer !== null) {
    window.clearTimeout(timer)
    timer = null
  }
  let ok = false
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(props.text)
      ok = true
    } else {
      ok = legacyCopy(props.text)
    }
  } catch {
    ok = legacyCopy(props.text)
  }
  state.value = ok ? 'copied' : 'error'
  timer = window.setTimeout(() => {
    state.value = 'idle'
    timer = null
  }, 2000)
}

function legacyCopy(text: string): boolean {
  try {
    const ta = document.createElement('textarea')
    ta.value = text
    ta.setAttribute('readonly', '')
    ta.className = 'sr-only'
    document.body.appendChild(ta)
    ta.select()
    const ok = document.execCommand('copy')
    ta.remove()
    return ok
  } catch {
    return false
  }
}

onBeforeUnmount(() => {
  if (timer !== null) window.clearTimeout(timer)
})
</script>

<template>
  <button
    type="button"
    class="copy-btn"
    :class="[state, { copied: state === 'copied' }]"
    :aria-label="state === 'copied' ? '已复制' : `复制 ${label}`"
    @click="copy"
  >
    <span class="copy-icon" aria-hidden="true">
      <svg v-if="state !== 'copied'" class="copy-glyph" viewBox="0 0 16 16">
        <rect x="5" y="5" width="8" height="9" rx="1.5" fill="none" stroke="currentColor" stroke-width="1.4" />
        <path d="M3 11V3.5A1.5 1.5 0 014.5 2H10" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" />
      </svg>
      <svg v-else class="copy-check" viewBox="0 0 16 16">
        <path d="M3 8.5l3.2 3.2L13 4.5" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" />
      </svg>
    </span>
    <span class="copy-label" aria-live="polite">{{ state === 'copied' ? '已复制' : state === 'error' ? '复制失败' : label }}</span>
  </button>
</template>
