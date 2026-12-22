<script setup lang="ts">
import { computed } from 'vue'

/**
 * 逐标签校准曲线（ui-motion skill 29 · 折线画出来，用于校准曲线）：
 *   - 先出坐标再出数据：网格与刻度淡入，随后精确率 / 召回率两条折线一笔画出（stroke-dashoffset ≈ 1.2s ease-out）；
 *   - 数据点 < 5 个时退化为 500ms 淡入（29 的禁用条件）；
 *   - 当前阈值（info 虚线）/ 建议阈值（success 虚线）标记保留。
 * 原服务端 SVG（_render_calib_curve）结构逐项迁移：viewBox 620×132、PL/PR/PT/PB 40/12/12/18。
 */
const props = defineProps<{
  label: string
  threshold: number
  suggested: number
  curve: { t: number; p: number; r: number }[]
}>()

const W = 620
const H = 132
const PL = 40
const PR = 12
const PT = 12
const PB = 18
const iw = W - PL - PR
const ih = H - PT - PB

function px(t: number): number {
  return PL + ((t - 0.30) / 0.30) * iw
}
function py(v: number): number {
  return PT + (1.0 - Math.max(0, Math.min(1, v))) * ih
}

const horizontalLines = computed(() =>
  [0, 0.25, 0.5, 0.75, 1].map((v) => ({ y: py(v), label: v.toFixed(2) })),
)
const verticalLines = computed(() =>
  [0.30, 0.40, 0.50, 0.60].map((t) => ({ x: px(t), label: t.toFixed(2) })),
)

const ptsP = computed(() => props.curve.map((p) => ({ x: px(Number(p.t)), y: py(Number(p.p)) })))
const ptsR = computed(() => props.curve.map((p) => ({ x: px(Number(p.t)), y: py(Number(p.r)) })))
const polylineP = computed(() => ptsP.value.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' '))
const polylineR = computed(() => ptsR.value.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' '))

function lineLen(pts: { x: number; y: number }[]): number {
  let len = 0
  for (let i = 1; i < pts.length; i += 1) len += Math.hypot(pts[i].x - pts[i - 1].x, pts[i].y - pts[i - 1].y)
  return Math.ceil(len)
}
const lenP = computed(() => lineLen(ptsP.value))
const lenR = computed(() => lineLen(ptsR.value))
const sparse = computed(() => props.curve.length < 5)

const curVisible = computed(() => props.threshold >= 0.30 && props.threshold <= 0.60)
const sugVisible = computed(() => props.suggested >= 0.30 && props.suggested <= 0.60)
</script>

<template>
  <svg
    class="ai-calib"
    :class="{ 'sparse-points': sparse, 'drawing': !sparse }"
    :viewBox="`0 0 ${W} ${H}`"
    role="img"
    :aria-label="`标签 ${label} 校准曲线`"
  >
    <g class="cv-grid">
      <template v-for="(g, i) in horizontalLines" :key="`h-${i}`">
        <line :x1="PL" :y1="g.y" :x2="W - PR" :y2="g.y" stroke="var(--line)" />
        <text :x="PL - 5" :y="g.y + 3" class="cv-t">{{ g.label }}</text>
      </template>
      <template v-for="(g, i) in verticalLines" :key="`v-${i}`">
        <line :x1="g.x" :y1="PT" :x2="g.x" :y2="H - PB" stroke="var(--line)" />
        <text :x="g.x - 8" :y="H - 4" class="cv-t">{{ g.label }}</text>
      </template>
    </g>
    <polyline
      :points="polylineP"
      fill="none"
      stroke="var(--chart-2)"
      stroke-width="2"
      class="cv-line cv-line-p"
      :style="{ '--len': String(lenP) }"
    />
    <polyline
      :points="polylineR"
      fill="none"
      stroke="var(--warning)"
      stroke-width="2"
      class="cv-line cv-line-r"
      :style="{ '--len': String(lenR) }"
    />
    <template v-if="curVisible">
      <line :x1="px(threshold)" :y1="PT" :x2="px(threshold)" :y2="H - PB" stroke="var(--info)" stroke-width="1.4" stroke-dasharray="4,3" />
      <text :x="px(threshold) - 22" :y="PT + 10" class="cv-t" fill="var(--info)">当前 {{ threshold.toFixed(2) }}</text>
    </template>
    <template v-if="sugVisible">
      <line :x1="px(suggested)" :y1="PT" :x2="px(suggested)" :y2="H - PB" stroke="var(--success)" stroke-width="1.4" stroke-dasharray="6,3" />
      <text :x="px(suggested) + 4" :y="PT + 10" class="cv-t" fill="var(--success)">建议 {{ suggested.toFixed(2) }}</text>
    </template>
    <text :x="PL" :y="H - 4" class="calib-legend" fill="var(--chart-2)">— 精确率</text>
    <text :x="PL + 80" :y="H - 4" class="calib-legend" fill="var(--warning)">— 召回率</text>
  </svg>
</template>
