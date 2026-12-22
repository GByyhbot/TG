<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

/**
 * 数字滚动（ui-motion skill 92 · 金额平滑滚动）：0.8–1.2s easeOutCubic，千分位保持，
 * 结束时精确停在目标值。用于概览 KPI、统计数字。
 *   - 首次挂载从 0 滚入；之后数值变化从旧值滚到新值；
 *   - prefers-reduced-motion 下直接显示最终值（全局规则已关动画，这里跳过定时驱动）。
 */
const props = withDefaults(
  defineProps<{
    value: number
    duration?: number
    suffix?: string
    prefix?: string
    decimals?: number
  }>(),
  { duration: 1000, suffix: '', prefix: '', decimals: 0 },
)

const current = ref(0)
let raf = 0
let startAt = 0
let from = 0
let to = 0
let running = false

function fmt(v: number): string {
  if (!Number.isFinite(v)) return '0'
  return v.toLocaleString('zh-CN', {
    minimumFractionDigits: props.decimals,
    maximumFractionDigits: props.decimals,
  })
}

const display = computed(() => fmt(props.value))
const shown = computed(() => fmt(current.value))

function reduceMotion(): boolean {
  return (
    typeof window !== 'undefined' &&
    typeof window.matchMedia === 'function' &&
    window.matchMedia('(prefers-reduced-motion: reduce)').matches
  )
}

function easeOutCubic(t: number): number {
  return 1 - Math.pow(1 - t, 3)
}

function step(now: number): void {
  if (!running) return
  const elapsed = now - startAt
  const t = Math.min(1, elapsed / Math.max(1, props.duration))
  current.value = from + (to - from) * easeOutCubic(t)
  if (t < 1) {
    raf = requestAnimationFrame(step)
  } else {
    current.value = to
    running = false
  }
}

function animate(target: number): void {
  cancelAnimationFrame(raf)
  if (reduceMotion()) {
    current.value = target
    return
  }
  from = current.value
  to = target
  startAt = performance.now()
  running = true
  raf = requestAnimationFrame(step)
}

onMounted(() => {
  if (Number.isFinite(props.value)) animate(props.value)
})
watch(
  () => props.value,
  (next) => {
    if (Number.isFinite(next)) animate(next)
  },
)
onBeforeUnmount(() => cancelAnimationFrame(raf))
</script>

<template>
  <span class="count-up" :aria-label="display">{{ prefix }}{{ shown }}{{ suffix }}</span>
</template>
