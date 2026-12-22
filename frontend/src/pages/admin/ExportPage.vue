<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { fetchExportSummary, type ExportSummary } from '../../api/admin'

/**
 * 数据导出（/admin/export）：分类清单 + CSV / JSON 下载。
 *   动效：42 顶部进度条（导出按钮：先快后慢逼近 90%，完成冲线 200ms 淡出，页面保留不动）；
 *        导出清单表不加动效（要立刻看清）。
 */
const summary = ref<ExportSummary | null>(null)
const loading = ref(true)
const error = ref('')
const exportState = ref<'idle' | 'running' | 'done'>('idle')
const exportPct = ref(0)
const exportName = ref('')

function fmtMb(bytes: number): string {
  return `${(Number(bytes || 0) / 1048576).toFixed(1)} MB`
}

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    summary.value = await fetchExportSummary()
  } catch (e) {
    error.value = e instanceof Error ? e.message : '读取分类清单失败'
  } finally {
    loading.value = false
  }
}

let raf = 0
let startAt = 0

function tickProgress(): void {
  const elapsed = performance.now() - startAt
  // 42：前 250ms 冲到 30%，之后指数减速逼近 90%（不会自己走到 100%）
  const pct = elapsed < 250 ? (elapsed / 250) * 30 : 30 + (90 - 30) * (1 - Math.exp(-(elapsed - 250) / 1600))
  exportPct.value = Math.min(90, pct)
  raf = requestAnimationFrame(tickProgress)
}

function startExport(kind: 'csv' | 'json'): void {
  if (exportState.value === 'running') return
  exportName.value = kind
  exportState.value = 'running'
  exportPct.value = 0
  startAt = performance.now()
  raf = requestAnimationFrame(tickProgress)
  const url = `/admin/export/${kind}`
  const a = document.createElement('a')
  a.href = url
  a.download = ''
  document.body.appendChild(a)
  a.click()
  a.remove()
  // 浏览器下载不暴露进度：约 1.2s 后冲线并淡出（42：冲线 200ms）
  window.setTimeout(() => {
    cancelAnimationFrame(raf)
    exportPct.value = 100
    exportState.value = 'done'
    window.setTimeout(() => {
      exportState.value = 'idle'
      exportPct.value = 0
      exportName.value = ''
    }, 700)
  }, 1200)
}

const totalText = computed(() => {
  const s = summary.value
  if (!s) return ''
  return `共 ${s.categories.length} 个分类，图片 ${s.total.toLocaleString('zh-CN')} 张，占用 ${fmtMb(s.total_bytes)}。`
})

onMounted(() => {
  void load()
  window.addEventListener('beforeunload', () => cancelAnimationFrame(raf))
})
</script>

<template>
  <div v-if="exportState !== 'idle'" class="top-progress" :class="{ done: exportState === 'done' }" role="progressbar" aria-label="导出进度" :aria-valuenow="Math.round(exportPct)">
    <i :style="{ '--pct': exportPct + '%' }"></i>
  </div>

  <section class="config-section">
    <div class="section-head">
      <div>
        <span class="eyebrow">EXPORT</span>
        <h2>元数据导出</h2>
        <p>导出全库图片元数据。</p>
      </div>
    </div>
    <div class="export-actions">
      <a class="export-card csv" href="/admin/export/csv" @click.prevent="startExport('csv')">
        <span class="export-icon" aria-hidden="true">⬇</span>
        <span class="export-main"><b>下载 CSV</b><small>Excel / 表格软件可直接打开</small></span>
      </a>
      <a class="export-card json" href="/admin/export/json" @click.prevent="startExport('json')">
        <span class="export-icon" aria-hidden="true">⬇</span>
        <span class="export-main"><b>下载 JSON</b><small>保留全字段的结构化数据</small></span>
      </a>
    </div>

    <div class="section-head mt-2">
      <div>
        <span class="eyebrow">CATEGORIES</span>
        <h2>分类清单</h2>
        <p>{{ loading ? '加载中…' : error ? error : totalText }}</p>
      </div>
    </div>

    <div class="scroll-x">
      <table class="export-table">
        <thead><tr><th>分类</th><th>图片数</th><th>占用</th></tr></thead>
        <tbody>
          <template v-if="summary && summary.categories.length">
            <tr v-for="c in summary.categories" :key="c.category">
              <td>{{ c.category }}</td>
              <td>{{ c.count.toLocaleString('zh-CN') }}</td>
              <td>{{ fmtMb(c.bytes) }}</td>
            </tr>
          </template>
          <tr v-else><td colspan="3">{{ error ? '读取失败，请刷新重试' : '图库为空。' }}</td></tr>
        </tbody>
      </table>
    </div>
  </section>
</template>
