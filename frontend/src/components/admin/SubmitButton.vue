<script setup lang="ts">
import { ref } from 'vue'

/**
 * 提交按钮三连变（ui-motion skill 04 · Submit Morph）：
 *   点击后文字淡出 → 按钮收缩成圆形、中间转圈 → 成功后变绿并描出对勾（350ms）
 *   → 停留约 1 秒恢复原状；失败变红 + 摇头（幅度递减，约 400ms）。
 *   `submitting` 为 true 时禁用，防止重复提交。
 *
 * 用法：<SubmitButton kind="primary" :action="save">保存配置</SubmitButton>
 *   `action` 返回 Promise；resolve 视为成功、reject 视为失败。
 */
const props = withDefaults(
  defineProps<{
    /** 提交动作：resolve → 成功态；reject → 失败态 */
    action: () => Promise<unknown>
    kind?: 'primary' | 'danger' | 'secondary' | ''
    small?: boolean
    disabled?: boolean
    /** 成功后停留时长（ms），默认 1000（skill 04：约 1s 后恢复） */
    holdMs?: number
  }>(),
  { kind: '', small: false, disabled: false, holdMs: 1000 },
)

type Phase = 'idle' | 'loading' | 'success' | 'error'
const phase = ref<Phase>('idle')
let holdTimer: number | null = null
let errorTimer: number | null = null

async function run(): Promise<void> {
  if (phase.value === 'loading' || props.disabled) return
  clearTimers()
  phase.value = 'loading'
  try {
    await props.action()
    phase.value = 'success'
    holdTimer = window.setTimeout(() => {
      phase.value = 'idle'
      holdTimer = null
    }, props.holdMs)
  } catch {
    phase.value = 'error'
    errorTimer = window.setTimeout(() => {
      phase.value = 'idle'
      errorTimer = null
    }, 900)
  }
}

function clearTimers(): void {
  if (holdTimer !== null) {
    window.clearTimeout(holdTimer)
    holdTimer = null
  }
  if (errorTimer !== null) {
    window.clearTimeout(errorTimer)
    errorTimer = null
  }
}
</script>

<template>
  <button
    type="button"
    class="btn submit-morph"
    :class="[kind, { small, 'is-loading': phase === 'loading', 'is-success': phase === 'success', 'is-error': phase === 'error' }]"
    :disabled="disabled || phase === 'loading'"
    :aria-busy="phase === 'loading' ? 'true' : 'false'"
    @click="run"
  >
    <span class="submit-morph-label">{{ phase === 'success' ? '已完成' : phase === 'error' ? '失败' : '' }}<slot /></span>
    <span v-if="phase === 'loading'" class="submit-morph-spin" aria-hidden="true"></span>
    <svg v-if="phase === 'success'" class="submit-morph-check" viewBox="0 0 24 24" aria-hidden="true">
      <path d="M4 12.5l5 5L20 6.5" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" />
    </svg>
  </button>
</template>
