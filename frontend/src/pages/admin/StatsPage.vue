<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { fetchAnalytics, type AnalyticsPayload } from '../../api/admin'
import { useNotifyStore } from '../../stores/notify'

/**
 * 图库统计（/admin/stats）：分类占比 / 每日入库趋势 / AI 标签 Top20 / 频道排行。
 *
 * 动效（ui-motion skill）：
 *   - 28 柱子长出来：首次进入按阅读顺序依次长出（scaleY 从底部长出 450ms、错开 80ms、
 *     超调 6%）；分类超过 20 根时改为整体一起长（28 的禁用条件）；
 *   - 31 切换变形：切换 7/14/30 天时同一根柱子从旧高度平滑过渡（500ms 弹簧回弹），不清空重画；
 *   - 92 数字滚动：KPI 与柱值跟着图形滚动（CountUp）；
 *   - 29 折线画出来：趋势线一笔画出（stroke-dashoffset 约 1.2s），数据点 < 5 时退化为 500ms 淡入；
 *   - chart-empty 300ms 淡入。
 */
const notify = useNotifyStore()
const days = ref(14)
const loaded = ref(false)
const failed = ref(false)
const data = ref<AnalyticsPayload | null>(null)
const animating = ref(false)

let reqSeq = 0

const meta = computed(() => {
  if (failed.value) return '加载失败'
  if (!data.value) return '加载中…'
  const d = data.value
  const total = (d.categories || []).reduce((a, b) => a + Number(b.count || 0), 0)
  return `共 ${total.toLocaleString('zh-CN')} 张 · 分类 ${(d.categories || []).length} 个 · 频道 ${(d.channels || []).length} 个`
})

const categories = computed(() => (data.value?.categories || []).map((c) => ({ name: c.name, value: Number(c.count || 0) })))
const channels = computed(() => (data.value?.channels || []).map((c) => ({ name: c.name, value: Number(c.count || 0) })))
const tags = computed(() => (data.value?.tags || []).slice(0, 20).map((t) => ({ name: t.name, value: Number(t.count || 0) })))
const trend = computed(() => (data.value?.trend || []).slice().reverse())

const maxOf = (items: { value: number }[]): number => Math.max(1, ...items.map((x) => x.value))

function tint(i: number): string {
  return `var(--chart-${(i % 6) + 1})`
}

async function load(): Promise<void> {
  const seq = ++reqSeq
  failed.value = false
  animating.value = true
  try {
    const d = await fetchAnalytics(days.value)
    if (seq !== reqSeq) return
    data.value = d
    loaded.value = true
  } catch {
    if (seq !== reqSeq) return
    failed.value = true
    notify.error('统计数据加载失败，请检查登录状态')
  } finally {
    if (seq === reqSeq) {
      window.setTimeout(() => {
        if (seq === reqSeq) animating.value = false
      }, 900)
    }
  }
}

watch(days, () => void load())
onMounted(() => void load())

/* ── 趋势图几何（viewBox 620×220） ── */
const W = 620
const H = 220
const PAD_L = 34
const PAD_R = 10
const PAD_T = 14
const PAD_B = 26
const iw = W - PAD_L - PAD_R
const ih = H - PAD_T - PAD_B

const trendGeom = computed(() => {
  const items = trend.value
  const max = Math.max(1, ...items.map((x) => Number(x.count || 0)))
  const bw = items.length ? iw / items.length : iw
  const bars = items.map((it, i) => {
    const x = PAD_L + i * bw + bw * 0.25
    const h = (Number(it.count || 0) / max) * ih
    return {
      key: it.day,
      x,
      y: PAD_T + ih - h,
      width: bw * 0.5,
      height: h,
      center: x + bw * 0.25,
      label: `${it.day}：${it.count} 张`,
    }
  })
  const pts = bars.map((b) => ({ x: b.center, y: b.y }))
  const polyline = pts.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' ')
  const lineLen = pts.reduce((acc, p, i) => (i === 0 ? 0 : acc + Math.hypot(p.x - pts[i - 1].x, p.y - pts[i - 1].y)), 0)
  const grid = [0, 1, 2, 3, 4].map((g) => {
    const gy = PAD_T + ih - (ih * g) / 4
    return { y: gy, label: String(Math.round((max * g) / 4)) }
  })
  const step = Math.max(1, Math.round(items.length / 8))
  const labels = items
    .map((it, i) => ({ day: it.day, x: PAD_L + i * bw + bw / 2, show: i % step === 0 || i === items.length - 1 }))
    .filter((l) => l.show)
  return { bars, pts, polyline, lineLen, grid, labels, max }
})
</script>

<template>
  <div class="stats-head ui-form">
    <div class="section-title">图库统计</div>
    <div class="meta" id="stats-meta">{{ meta }}</div>
    <label class="days-picker">趋势天数
      <select id="trend-days" v-model.number="days">
        <option :value="7">7 天</option>
        <option :value="14">14 天</option>
        <option :value="30">30 天</option>
      </select>
    </label>
  </div>

  <div class="stats-grid">
    <section class="ui-card stats-card">
      <h2 class="stats-title">分类占比</h2>
      <div id="chart-categories" class="chart-box">
        <p v-if="failed" class="chart-empty fade-in">数据加载失败，请检查登录状态</p>
        <p v-else-if="!loaded" class="chart-empty fade-in">加载中…</p>
        <div v-else-if="categories.length" class="hbar-wrap">
          <div v-for="(it, i) in categories" :key="it.name" class="hbar-row">
            <span class="hbar-label" :title="it.name">{{ it.name }}</span>
            <span class="hbar-track">
              <span
                class="hbar-fill"
                :class="{ 'grow-in': loaded, 'no-over': categories.length > 20 }"
                :style="{ '--pct': Math.round((it.value / maxOf(categories)) * 100) + '%', '--tint': tint(i), '--i': String(Math.min(i, 20)) }"
              ></span>
            </span>
            <span class="hbar-val">{{ it.value }}</span>
          </div>
        </div>
        <p v-else class="chart-empty fade-in">暂无分类数据</p>
      </div>
    </section>

    <section class="ui-card stats-card">
      <h2 class="stats-title">每日入库趋势</h2>
      <div id="chart-trend" class="chart-box">
        <p v-if="failed" class="chart-empty fade-in">数据加载失败，请检查登录状态</p>
        <p v-else-if="!loaded" class="chart-empty fade-in">加载中…</p>
        <svg v-else-if="trend.length" viewBox="0 0 620 220" class="spark-svg" :class="{ morphing: animating, 'thin-points': trend.length < 5 }">
          <defs>
            <linearGradient id="trendBar" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stop-color="var(--accent-strong)" stop-opacity=".95" />
              <stop offset="100%" stop-color="var(--accent)" stop-opacity=".25" />
            </linearGradient>
          </defs>
          <g>
            <template v-for="(g, gi) in trendGeom.grid" :key="gi">
              <line :x1="PAD_L" :y1="g.y" :x2="W - PAD_R" :y2="g.y" stroke="var(--line)" stroke-width="1" />
              <text :x="PAD_L - 6" :y="g.y + 4" text-anchor="end" class="axis-label">{{ g.label }}</text>
            </template>
          </g>
          <polyline
            :points="trendGeom.polyline"
            fill="none"
            class="spark-line draw-line"
            stroke-width="2"
            stroke-linejoin="round"
            stroke-linecap="round"
            opacity=".9"
            :style="{ '--len': String(Math.ceil(trendGeom.lineLen)) }"
          />
          <line
            v-for="p in trendGeom.pts"
            :key="`d-${Math.round(p.x)}-${Math.round(p.y)}`"
            :x1="p.x" :y1="p.y" :x2="p.x" :y2="p.y"
            class="spark-dot"
            stroke-width="5"
            stroke-linecap="round"
          />
          <rect
            v-for="(b, bi) in trendGeom.bars"
            :key="`b-${b.key}`"
            :x="b.x" :y="b.y" :width="b.width" :height="Math.max(0, b.height)" rx="3"
            fill="url(#trendBar)"
            class="bar-grow"
            :style="{ '--i': String(bi) }"
          ><title>{{ b.label }}</title></rect>
          <text
            v-for="l in trendGeom.labels"
            :key="`l-${l.day}`"
            :x="l.x" :y="H - PAD_B + 14" text-anchor="middle" class="axis-label"
          >{{ l.day.slice(5) }}</text>
        </svg>
        <p v-else class="chart-empty fade-in">暂无数据</p>
      </div>
    </section>

    <section class="ui-card stats-card">
      <h2 class="stats-title">AI 标签占比（Top 20）</h2>
      <div id="chart-tags" class="chart-box">
        <p v-if="failed" class="chart-empty fade-in">数据加载失败，请检查登录状态</p>
        <p v-else-if="!loaded" class="chart-empty fade-in">加载中…</p>
        <div v-else-if="tags.length" class="hbar-wrap">
          <div v-for="(it, i) in tags" :key="it.name" class="hbar-row">
            <span class="hbar-label" :title="it.name">{{ it.name }}</span>
            <span class="hbar-track">
              <span
                class="hbar-fill"
                :class="{ 'grow-in': loaded, 'no-over': tags.length > 20 }"
                :style="{ '--pct': Math.round((it.value / maxOf(tags)) * 100) + '%', '--tint': tint(i), '--i': String(Math.min(i, 20)) }"
              ></span>
            </span>
            <span class="hbar-val">{{ it.value }}</span>
          </div>
        </div>
        <p v-else class="chart-empty fade-in">暂无标签数据（可先在 AI 分类中打标）</p>
      </div>
    </section>

    <section class="ui-card stats-card wide">
      <h2 class="stats-title">频道热度排行（Top 20）</h2>
      <div id="chart-channels" class="chart-box">
        <p v-if="failed" class="chart-empty fade-in">数据加载失败，请检查登录状态</p>
        <p v-else-if="!loaded" class="chart-empty fade-in">加载中…</p>
        <div v-else-if="channels.length" class="hbar-wrap">
          <div v-for="(it, i) in channels" :key="it.name" class="hbar-row">
            <span class="hbar-label" :title="it.name">{{ it.name }}</span>
            <span class="hbar-track">
              <span
                class="hbar-fill"
                :class="{ 'grow-in': loaded, 'no-over': channels.length > 20 }"
                :style="{ '--pct': Math.round((it.value / maxOf(channels)) * 100) + '%', '--tint': tint(i), '--i': String(Math.min(i, 20)) }"
              ></span>
            </span>
            <span class="hbar-val">{{ it.value }}</span>
          </div>
        </div>
        <p v-else class="chart-empty fade-in">暂无频道数据</p>
      </div>
    </section>
  </div>
</template>
