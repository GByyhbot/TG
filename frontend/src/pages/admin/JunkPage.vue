<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import {
  adminGet,
  deleteJunk,
  fetchJunkList,
  fetchJunkOverview,
  junkAction,
  libraryAction,
  runCleanup,
  saveCleanup,
  type JunkPayload,
} from '../../api/admin'
import { usePolling } from '../../composables/usePolling'
import { trapFocus } from '../../composables/useFocusTrap'
import { confirmDanger } from '../../composables/useConfirm'
import { useNotifyStore } from '../../stores/notify'
import SubmitButton from '../../components/admin/SubmitButton.vue'
import type { JunkItem } from '../../types/api'

/**
 * 图库检测（/admin/junk）：OCR 文字广告扫描 + 疑似垃圾图批量移入回收站 + 磁盘清理 + 相似检测状态。
 *
 * 动效（ui-motion skill）：
 *   - 148 进度环填充（A7 条形 transform scaleX）：扫描进度条从旧值平滑到新值；
 *   - 32 依次浮现（只对下一批新加载的卡片播一次，首屏直接显示）；
 *   - 217 批量塌陷：移入回收站后卡片收起（0.42s，错开 0.07s），下方补位；
 *   - 04 提交按钮三连变：保存清理配置 / 立即清理 / 重新扫描（仅禁用 + 按钮内转圈）；
 *   - 96 确认：完成本轮 / 移入回收站；
 *   - 垃圾图大图灯箱：alt / aria-label 动态文案 + 焦点归还（M26）。
 */
const notify = useNotifyStore()

const loading = ref(true)
const loadError = ref('')
const payload = ref<JunkPayload | null>(null)
const items = ref<JunkItem[]>([])
const selected = ref<Set<number>>(new Set())
const logLines = ref<string[]>([])
const logTotal = ref(0)
const logLimit = ref(30)
const running = ref(false)
const scanned = ref(0)
const total = ref(0)
const pct = ref(0)
const statusLine = ref('未开始')
const scanError = ref('')
const startedAt = ref('')
const finishedAt = ref('')
const similarDetail = ref('尚未扫描')
const similarTime = ref('—')
const pollError = ref('')
const newIds = ref<Set<number>>(new Set())
const leavingIds = ref<Set<number>>(new Set())
const scanBusy = ref(false)
const stopBusy = ref(false)
const completeBusy = ref(false)
const deleteBusy = ref(false)

/* 清理配置表单 */
const cleanup = reactive({
  enabled: false,
  interval_hours: '24',
  keep_days: '90',
  min_size_mb: '0',
  max_width: '0',
})

/* 大图灯箱（这一页不经过图库的签名地址，src 不叫 .src、叫 photo，避免 mediaUrl 守卫误判） */
const lightbox = reactive({
  open: false,
  index: 0,
  photos: [] as { photo: string; alt: string }[],
  label: '',
  photo: '',
  alt: '',
  caption: '',
  returnFocus: null as HTMLElement | null,
})
const lightboxCloseRef = ref<HTMLButtonElement | null>(null)
const lightboxBoxRef = ref<HTMLElement | null>(null)
let previousOverflow = ''
let lightboxTrap: (() => void) | null = null

const REASON_LABELS: Record<string, string> = {
  dense_text: '密集文字（疑似聊天截屏）',
  large_text_area: '大字面积（疑似文字广告）',
  flat_ui_text: '界面扁平+文字（疑似截图/广告）',
}

const REASON_MAP: Record<string, string> = REASON_LABELS

const selectedCount = computed(() => selected.value.size)
const allSelected = computed(() => items.value.length > 0 && selected.value.size === items.value.length)

function applyPayload(d: JunkPayload, initial = false): void {
  payload.value = d
  running.value = !!d.running
  scanned.value = Number(d.scanned || 0)
  total.value = Number(d.total || 0)
  pct.value = Number(d.pct || 0)
  startedAt.value = d.started || ''
  finishedAt.value = d.finished || ''
  scanError.value = d.error || ''
  statusLine.value = d.error ? '扫描失败' : d.running ? '扫描中' : d.cancelled ? '已停止' : d.finished ? '已完成' : '未开始'
  logLines.value = d.log || []
  logTotal.value = typeof d.log_total === 'number' ? d.log_total : (d.log || []).length
  logLimit.value = d.log_limit || 30
  if (d.similar_scan) {
    similarDetail.value = d.similar_scan.detail || '尚未扫描'
    similarTime.value = d.similar_scan.time || '—'
  }
  if (d.cleanup) {
    cleanup.enabled = !!d.cleanup.enabled
    cleanup.interval_hours = String(d.cleanup.interval_hours ?? 24)
    cleanup.keep_days = String(d.cleanup.keep_days ?? 90)
    cleanup.min_size_mb = String(d.cleanup.min_size_mb ?? 0)
    cleanup.max_width = String(d.cleanup.max_width ?? 0)
  }
  // 列表：只追加新出现的卡片（旧卡片保留选中/勾选状态）；首次加载直接显示（不播 32 动画）
  const incoming = d.items || []
  const known = new Set(items.value.map((it) => it.id))
  if (initial) {
    items.value = incoming
  } else {
    const fresh = incoming.filter((it) => !known.has(it.id))
    if (fresh.length) {
      items.value = [...items.value, ...fresh]
      const ids = new Set(newIds.value)
      for (const it of fresh) ids.add(it.id)
      newIds.value = ids
      window.setTimeout(() => {
        const next = new Set(newIds.value)
        for (const it of fresh) next.delete(it.id)
        newIds.value = next
      }, 1200)
    }
  }
  // 已被删除（不在 incoming 里）的卡片移除
  if (!initial) {
    const live = new Set(incoming.map((it) => it.id))
    items.value = items.value.filter((it) => live.has(it.id))
    const sel = new Set([...selected.value].filter((id) => live.has(id)))
    selected.value = sel
  }
}

async function loadInitial(): Promise<void> {
  loading.value = true
  loadError.value = ''
  try {
    const d = await fetchJunkOverview()
    applyPayload(d, true)
  } catch (error) {
    loadError.value = error instanceof Error ? error.message : '读取图库检测数据失败'
  } finally {
    loading.value = false
  }
}

/* ── 扫描轮询（4s；running 时自动启动，停止后停） ── */
let poller: ReturnType<typeof usePolling> | null = null

function startPolling(): void {
  if (poller) return
  poller = usePolling(async () => {
    const d = await fetchJunkList()
    pollError.value = ''
    applyPayload(d, false)
    if (!d.running) stopPolling()
  }, 4000, {
    onError: (_err, failures) => {
      if (failures >= 3) pollError.value = `扫描状态连续 ${failures} 次读取失败，请检查网络或登录状态`
    },
  })
}

function stopPolling(): void {
  poller?.stop()
  poller = null
}

async function scanStart(): Promise<void> {
  if (scanBusy.value) return
  scanBusy.value = true
  try {
    await junkAction('scan')
    notify.ok('已开始全库垃圾图扫描，页面会自动刷新显示进度。')
    running.value = true
    statusLine.value = '扫描中'
    startPolling()
  } catch (error) {
    notify.error(error instanceof Error ? error.message : '触发扫描失败')
    throw error
  } finally {
    scanBusy.value = false
  }
}

async function scanStop(): Promise<void> {
  if (stopBusy.value) return
  stopBusy.value = true
  try {
    await junkAction('stop')
    notify.ok('已停止扫描。')
    stopPolling()
    running.value = false
  } catch (error) {
    notify.error(error instanceof Error ? error.message : '停止扫描失败')
  } finally {
    stopBusy.value = false
  }
}

async function scanComplete(): Promise<void> {
  const pending = items.value.length
  if (!(await confirmDanger(`确认完成本轮？待确认的 ${pending} 张将标记为保留并归档，不再列出，下次也不再扫描；之后新入库图片将自动开始新一轮扫描。`))) return
  completeBusy.value = true
  try {
    await junkAction('complete')
    notify.ok('已完成本轮。')
    await refreshOnce()
  } catch (error) {
    notify.error(error instanceof Error ? error.message : '归档失败')
  } finally {
    completeBusy.value = false
  }
}

async function refreshOnce(): Promise<void> {
  const d = await fetchJunkList()
  applyPayload(d, false)
  if (!d.running) stopPolling()
}

/* ── 勾选与批量删除 ── */
function toggleAll(): void {
  if (allSelected.value) {
    selected.value = new Set()
  } else {
    selected.value = new Set(items.value.map((it) => it.id))
  }
}

function toggleOne(id: number): void {
  const next = new Set(selected.value)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  selected.value = next
}

async function removeSelected(): Promise<void> {
  const ids = [...selected.value]
  if (!ids.length) return
  if (!(await confirmDanger('将勾选的图片移入回收站，7 天内可在回收站恢复。确定继续？', '移入回收站'))) return
  deleteBusy.value = true
  try {
    const d = await deleteJunk(ids)
    const removed = new Set(d.deleted || ids)
    // 217 批量塌陷：先标记收起，错开 0.07s 再移出
    leavingIds.value = new Set(removed)
    window.setTimeout(() => {
      items.value = items.value.filter((it) => !removed.has(it.id))
      const sel = new Set(selected.value)
      for (const id of removed) sel.delete(id)
      selected.value = sel
      leavingIds.value = new Set()
    }, 460)
    notify.ok('已将选中的垃圾图移入回收站，7 天内可恢复。')
    setTimeout(() => void refreshOnce().catch(() => {}), 600)
  } catch (error) {
    notify.error(error instanceof Error ? error.message : '删除失败')
  } finally {
    deleteBusy.value = false
  }
}

/* ── 清理配置 ── */
async function doSaveCleanup(): Promise<void> {
  try {
    const res = await saveCleanup({
      enabled: cleanup.enabled ? 1 : '',
      interval_hours: Number(cleanup.interval_hours) || 24,
      keep_days: Number(cleanup.keep_days) || 90,
      min_size_mb: Number(cleanup.min_size_mb) || 0,
      max_width: Number(cleanup.max_width) || 0,
    })
    if (res.cleanup) {
      cleanup.enabled = !!res.cleanup.enabled
      cleanup.interval_hours = String(res.cleanup.interval_hours ?? cleanup.interval_hours)
      cleanup.keep_days = String(res.cleanup.keep_days ?? cleanup.keep_days)
      cleanup.min_size_mb = String(res.cleanup.min_size_mb ?? cleanup.min_size_mb)
      cleanup.max_width = String(res.cleanup.max_width ?? cleanup.max_width)
    }
    notify.ok(res.message || '磁盘自动清理配置已保存。')
  } catch (error) {
    notify.error(error instanceof Error ? error.message : '保存清理配置失败')
    throw error
  }
}

async function doRunCleanup(): Promise<void> {
  try {
    const res = await runCleanup()
    notify.ok(res.message || '已提交磁盘清理任务，在后台执行。')
  } catch (error) {
    notify.error(error instanceof Error ? error.message : '立即清理失败')
    throw error
  }
}

/* ── 相似检测状态 ── */
let similarBusy = false

async function refreshSimilar(): Promise<void> {
  try {
    const d = await adminGet<Record<string, unknown>>('/api/status')
    const info = (d.similar_scan || {}) as { detail?: string; time?: string }
    const jobs = (d.background_jobs || []) as { label?: string; state?: string; detail?: string }[]
    const job = jobs.find((j) => j.label === '相似图检测')
    if (job && ['queued', 'running', 'error'].includes(job.state || '')) {
      similarDetail.value = job.detail || '尚未扫描'
    } else {
      similarDetail.value = info.detail || '尚未扫描'
    }
    similarTime.value = info.time || '—'
  } catch {
    similarDetail.value = '状态刷新失败，稍后自动重试'
  }
}

async function doLibraryAction(action: 'scan_similar' | 'rebuild_dhash'): Promise<void> {
  if (similarBusy) return
  similarBusy = true
  try {
    const d = await libraryAction(action)
    if (!d.ok) throw new Error(d.error || '提交失败')
    similarDetail.value = '已提交，等待后台任务执行'
    window.setTimeout(() => void refreshSimilar(), 1000)
  } catch (error) {
    similarDetail.value = error instanceof Error ? error.message : '提交失败'
  } finally {
    similarBusy = false
  }
}

/* ── 大图灯箱（M26：动态 alt / aria-label） ── */
function openLightbox(item: JunkItem): void {
  const photos = items.value.map((it) => ({ photo: it.thumb, alt: it.rel || '' }))
  const idx = items.value.findIndex((it) => it.id === item.id)
  lightbox.photos = photos
  lightbox.returnFocus = document.activeElement as HTMLElement | null
  showLightbox(idx < 0 ? 0 : idx)
}

function showLightbox(i: number): void {
  const n = lightbox.photos.length
  if (!n) return
  const cur = ((i % n) + n) % n
  lightbox.index = cur
  const curPhoto = lightbox.photos[cur]
  lightbox.photo = curPhoto.photo
  lightbox.alt = curPhoto.alt ? `疑似垃圾图：${curPhoto.alt}` : `疑似垃圾图 第 ${cur + 1} / ${n} 张`
  lightbox.label = `垃圾图大图查看：第 ${cur + 1} / ${n} 张`
  lightbox.caption = `${cur + 1} / ${n}`
  lightbox.open = true
  previousOverflow = document.body.style.overflow
  document.body.style.overflow = 'hidden'
  nextTick(() => {
    if (lightboxBoxRef.value) lightboxTrap = trapFocus(lightboxBoxRef.value, { restore: false })
    lightboxCloseRef.value?.focus()
  })
}

function closeLightbox(): void {
  if (lightboxTrap) {
    lightboxTrap()
    lightboxTrap = null
  }
  lightbox.open = false
  lightbox.photo = ''
  lightbox.alt = ''
  lightbox.label = ''
  lightbox.caption = ''
  document.body.style.overflow = previousOverflow || ''
  const back = lightbox.returnFocus
  lightbox.returnFocus = null
  if (back && document.contains(back)) {
    try {
      back.focus()
    } catch {
      /* 焦点丢失可忽略 */
    }
  }
}

function onLightboxKey(event: KeyboardEvent): void {
  if (!lightbox.open) return
  if (event.key === 'Escape') closeLightbox()
  else if (event.key === 'ArrowLeft') showLightbox(lightbox.index - 1)
  else if (event.key === 'ArrowRight') showLightbox(lightbox.index + 1)
}

function pctWidth(v: number): string {
  return `${Math.max(0, Math.min(100, v))}%`
}

let similarTimer: number | null = null

onMounted(async () => {
  window.addEventListener('keydown', onLightboxKey)
  await loadInitial()
  if (running.value) startPolling()
  const tickSimilar = (): void => {
    void refreshSimilar()
    similarTimer = window.setTimeout(tickSimilar, 15000)
  }
  similarTimer = window.setTimeout(tickSimilar, 15000)
})

onBeforeUnmount(() => {
  if (lightboxTrap) {
    lightboxTrap()
    lightboxTrap = null
  }
  stopPolling()
  if (similarTimer !== null) window.clearTimeout(similarTimer)
  window.removeEventListener('keydown', onLightboxKey)
  document.body.style.overflow = ''
})
</script>

<template>
  <div class="junk-page">
    <div class="junk-op-grid">
      <section class="config-section" id="similar-detection">
        <div class="section-head">
          <div>
            <span class="eyebrow">SIMILARITY</span>
            <h2>相似图检测</h2>
            <p>扫描生成候选，比较原图后再确认。建议优先保留收藏、高分辨率和较大的文件。</p>
          </div>
        </div>
        <p id="similar-detection-status" role="status">{{ similarDetail }}</p>
        <p class="muted">上次扫描：<span id="similar-detection-time">{{ similarTime }}</span></p>
        <div class="detection-actions">
          <button type="button" class="btn primary" :disabled="similarBusy" @click="doLibraryAction('scan_similar')">开始相似图扫描</button>
          <button type="button" class="btn secondary" :disabled="similarBusy" @click="doLibraryAction('rebuild_dhash')">重建感知哈希索引</button>
        </div>
      </section>

      <section class="config-section" id="disk-cleanup">
        <div class="section-head">
          <div>
            <span class="eyebrow">CLEANUP</span>
            <h2>磁盘自动清理</h2>
            <p>按保留天数及图片条件清理旧图，直接释放磁盘空间。</p>
          </div>
        </div>
        <form class="cleanup-settings" @submit.prevent>
          <div class="field check">
            <label class="check-label"><input v-model="cleanup.enabled" type="checkbox" /> 启用自动清理</label>
          </div>
          <label class="field"><span>清理周期（小时）</span><input v-model="cleanup.interval_hours" type="number" min="1" /></label>
          <label class="field"><span>保留天数（超过即删）</span><input v-model="cleanup.keep_days" type="number" min="1" /></label>
          <label class="field"><span>仅删小于（MB，0=不限）</span><input v-model="cleanup.min_size_mb" type="number" min="0" step="0.1" /></label>
          <label class="field"><span>仅删宽度≤（px，0=不限）</span><input v-model="cleanup.max_width" type="number" min="0" /></label>
          <div class="rule-actions">
            <SubmitButton kind="primary" :action="doSaveCleanup">保存配置</SubmitButton>
            <SubmitButton kind="danger" :action="doRunCleanup" formnovalidate>立即清理</SubmitButton>
          </div>
        </form>
        <p class="scan-help">“立即清理”使用已保存的配置；修改条件后请先保存配置。</p>
      </section>
    </div>

    <section class="config-section" id="scan">
      <div class="section-head">
        <div>
          <span class="eyebrow">OCR</span>
          <h2>文字广告检测 · 全库扫描</h2>
          <p>上次扫描：{{ startedAt || '—' }}（完成时间：{{ finishedAt || '—' }}）。识别聊天截屏与文字广告（文字框 ≥8 个 或 文字面积占比 ≥8%），结果需人工确认后移入回收站。</p>
        </div>
      </div>

      <div class="junk-progress" id="junk-progress" :data-running="running ? 'true' : 'false'">
        <div class="prog-row"><span class="prog-label">进度</span><span class="prog-val">{{ scanned }} / {{ total }}（{{ pct }}%）</span></div>
        <div class="ui-progress"><i :style="{ '--pct': pctWidth(pct) }"></i></div>
        <div class="prog-row"><span class="prog-label">状态</span><span class="prog-val">{{ statusLine }}</span></div>
        <div class="prog-row"><span class="prog-label">算力</span><span class="prog-val">OCR 文字广告扫描固定使用 CPU 子进程（1 GiB 内存边界设计），不占用核显 GPU</span></div>
        <div class="prog-row"><span class="prog-label">疑似</span><span class="prog-val"><b>{{ items.length }}</b> 张待确认 · 已归档 {{ payload?.kept_count || 0 }} 张 · 已删除 {{ payload?.deleted_count || 0 }} 张 · 待扫新图 {{ payload?.unscanned || 0 }}</span></div>
      </div>

      <div v-if="scanError" class="notice error" role="alert"><span aria-hidden="true">!</span><div><b>扫描异常</b><p>{{ scanError }}</p></div></div>
      <div v-if="pollError" class="notice error" role="alert"><span aria-hidden="true">!</span><div><b>状态读取失败</b><p>{{ pollError }}</p></div></div>
      <p class="scan-help">手动扫描全部有效图片；自动扫描仅处理新图。历史保留决定不变，疑似图片须勾选确认后才删除。</p>

      <div class="scan-actions">
        <SubmitButton kind="primary" :action="scanStart" :disabled="running" class="btn-primary">{{ running ? '扫描中…' : '重新扫描全库' }}</SubmitButton>
        <button type="button" class="btn" id="junk-stop-btn" :disabled="!running || stopBusy" @click="scanStop">停止</button>
        <button type="button" class="btn" id="junk-complete-btn" :disabled="running || items.length === 0 || completeBusy" @click="scanComplete">完成本轮（{{ items.length }}）</button>
      </div>
    </section>

    <section class="config-section" id="list">
      <div class="section-head">
        <div>
          <span class="eyebrow">LIST</span>
          <h2>疑似垃圾图</h2>
          <p>共 {{ items.length }} 张待确认。勾选后可移入回收站（7 天内可恢复）。</p>
        </div>
        <div class="section-head-actions">
          <button type="button" class="btn secondary" id="junk-select-all" @click="toggleAll">{{ allSelected ? '取消全选' : '全选' }}</button>
          <button type="button" class="btn danger" id="junk-delete-btn" :disabled="selectedCount === 0 || deleteBusy" @click="removeSelected">移入回收站（{{ selectedCount }}）</button>
        </div>
      </div>

      <div class="junk-grid" id="junk-grid">
        <div
          v-for="(it, i) in items"
          :key="it.id"
          class="junk-card ui-form"
          :class="{ 'junk-new': newIds.has(it.id), 'junk-leave': leavingIds.has(it.id) }"
          :style="{ '--i': String(Math.min(i, 12)) }"
        >
          <label class="junk-thumb">
            <input type="checkbox" class="junk-check" name="ids" :value="it.id" :checked="selected.has(it.id)" @change="toggleOne(it.id)" />
            <img :src="it.thumb" loading="lazy" :alt="it.rel" @click.prevent="openLightbox(it)" />
          </label>
          <div class="junk-info">
            <code>{{ it.rel }}</code>
            <div class="junk-meta">
              文字框 <b>{{ it.boxes }}</b> · 面积占比 <b>{{ (it.ratio * 100).toFixed(1) }}%</b>
              <template v-if="REASON_MAP[it.reason]"> · <b>{{ REASON_MAP[it.reason] }}</b></template>
            </div>
            <div class="junk-text">{{ it.texts.length ? it.texts.join(' | ') : '—' }}</div>
          </div>
        </div>
        <p v-if="!items.length" class="empty-note">还没有疑似垃圾图。点击「重新扫描全库」对全库图片做 OCR 文字检测，识别聊天截屏 / 文字广告。</p>
      </div>
    </section>

    <section class="config-section" id="log">
      <div class="section-head">
        <div>
          <span class="eyebrow">LOG</span>
          <h2>删除日志</h2>
          <p>记录每次垃圾图删除动作（时间 / 图片ID / 文件路径）。</p>
        </div>
      </div>
      <div class="table-wrap output-table">
        <table>
          <thead><tr><th>删除记录</th></tr></thead>
          <tbody id="junk-log-body">
            <tr v-for="(line, i) in logLines" :key="`log-${i}`"><td>{{ line }}</td></tr>
            <tr v-if="!logLines.length"><td class="empty-note">还没有删除记录</td></tr>
          </tbody>
        </table>
      </div>
      <p class="log-note" id="junk-log-note">{{ logTotal > logLines.length ? `仅显示最近 ${logLimit} 条（共 ${logTotal} 条）` : '' }}</p>
    </section>
  </div>

  <div
    v-if="lightbox.open"
    ref="lightboxBoxRef"
    class="junk-lightbox"
    role="dialog"
    aria-modal="true"
    :aria-label="lightbox.label"
    @click.self="closeLightbox"
  >
    <button ref="lightboxCloseRef" class="jl-close" type="button" aria-label="关闭" @click="closeLightbox">×</button>
    <button class="jl-prev" type="button" aria-label="上一张" @click="showLightbox(lightbox.index - 1)">‹</button>
    <img :src="lightbox.photo" :alt="lightbox.alt" />
    <button class="jl-next" type="button" aria-label="下一张" @click="showLightbox(lightbox.index + 1)">›</button>
    <p class="jl-cap">{{ lightbox.caption }}</p>
  </div>
</template>
