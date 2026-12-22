<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { adminPost, cancelTask, fetchDashboard, restoreBackup, retryGpu } from '../../api/admin'
import { HttpError } from '../../api/http'
import CountUp from '../../components/admin/CountUp.vue'
import SubmitButton from '../../components/admin/SubmitButton.vue'
import { confirmDanger } from '../../composables/useConfirm'
import { useNotifyStore } from '../../stores/notify'
import { useSessionStore } from '../../stores/session'
import type { DashboardStatus } from '../../types/api'

/**
 * 运行概览（/admin）。
 *   动效：KPI 数字 92 滚动、进度条 A7（transform scaleX）、任务进度环 F3（148）、
 *        后台任务/最近错误列表 F4 淡入、GPU 重探 F5（04 三连变）、配置恢复 96 确认。
 *   轮询：/api/status 15s（隐藏即停、401 停、失败指数退避），与旧 admin.js 同口径。
 */
const notify = useNotifyStore()
const session = useSessionStore()

const status = ref<DashboardStatus | null>(null)
const backups = ref<string[]>([])
const loading = ref(true)
const loadError = ref('')
const refreshState = ref<'idle' | 'loading' | 'failed'>('idle')
const refreshFailures = ref(0)
const nextRefreshAt = ref(0)
const nowTick = ref(Date.now())
const restoreBackupName = ref('')
const busyAction = ref('')

let refreshTimer: number | null = null
let clockTimer: number | null = null

const BACKEND_TEXT: Record<string, string> = {
  'ov-gpu': '核显 GPU（OpenVINO）',
  'ort-cpu': 'CPU（onnxruntime）',
}

const healthy = computed(() => !!status.value?.healthy)
const telegramConnected = computed(() => !!status.value?.telegram_connected)

function backendLabel(backend: string | null | undefined): string {
  if (!backend) return '尚未加载模型'
  return BACKEND_TEXT[backend] ?? '未知'
}

/* 推理设备卡文案（与迁移前 dashboard.py / admin.js 同一口径） */
const inference = computed(() => {
  const d = status.value || {}
  const backend = d.inference_backend || (d.ai_classify as { queue?: { backend?: string } } | undefined)?.queue?.backend || ''
  const fbCount = Number(d.inference_fallback_count || 0)
  const gpuReady = !!d.inference_gpu_available
  const gpuName = d.inference_gpu_name || ''
  const error = d.inference_last_error || ''
  const cooldown = Number(d.inference_cooldown_seconds || 0)
  let main: string
  let detail: string
  let title: string
  if (fbCount > 0) {
    main = backendLabel(backend) === '尚未加载模型' && backend ? backendLabel(backend) : backendLabel(backend)
    if (!backend) main = '核显 GPU 就绪'
    detail = `GPU 回退 ${fbCount} 次 · CLIP·NudeNet · OCR：CPU`
    title = `GPU 回退 ${fbCount} 次 · CLIP·NudeNet · OCR：CPU（设计固定）` +
      (d.inference_last_fallback ? `，最近 ${d.inference_last_fallback}` : '') +
      (error ? `；最近错误：${error}` : '') +
      (cooldown > 0 ? `；冷却剩余 ${cooldown} 秒` : '')
  } else if (!backend && gpuReady) {
    main = '核显 GPU 就绪'
    detail = '空闲待机 · CLIP·NudeNet · OCR：CPU'
    title = gpuName
      ? `核显就绪（${gpuName}）· 空闲待机 · CLIP·NudeNet 懒加载后走 OpenVINO GPU · OCR：CPU`
      : detail
  } else {
    main = backendLabel(backend)
    detail = backend === 'ov-gpu' && gpuName ? `${gpuName} · CLIP·NudeNet · OCR：CPU` : 'CLIP·NudeNet · OCR：CPU（设计固定）'
    title = backend === 'ov-gpu' && gpuName
      ? `核显（${gpuName}）· CLIP·NudeNet 走 OpenVINO GPU · OCR：CPU（设计固定）`
      : detail
  }
  const showRetry = fbCount > 0 || cooldown > 0 || (!gpuReady && backend !== 'ov-gpu')
  return { main, detail, title, showRetry }
})

const memoryPct = computed(() => {
  const v = status.value?.memory_percent
  return v === null || v === undefined ? 0 : Math.max(0, Math.min(100, Number(v) || 0))
})
const diskUsedPct = computed(() => {
  const v = status.value?.disk_free_percent
  return v === null || v === undefined ? 0 : Math.max(0, Math.min(100, 100 - Number(v) || 0))
})
const memoryTone = computed(() => {
  const v = status.value?.memory_percent
  if (v === null || v === undefined) return ''
  return Number(v) >= 90 ? 'danger-card' : Number(v) >= 80 ? 'warn' : ''
})
const diskTone = computed(() => {
  const v = status.value?.disk_free_percent
  if (v === null || v === undefined) return ''
  return Number(v) <= 8 ? 'danger-card' : Number(v) <= 15 ? 'warn' : ''
})

/* 后台任务（含进度条 148：进度环/条形均走 --pct + transform scaleX） */
interface JobView {
  label: string
  state: string
  stateText: string
  time: string
  detail: string
  pct: number | null
  cancelable: boolean
}

const JOB_STATES: Record<string, string> = {
  running: '执行中',
  ok: '已完成',
  error: '失败',
  cancelled: '已取消',
  queued: '排队中',
  cancelling: '取消中',
  interrupted: '已中断',
  partial: '部分失败',
  paused: '已暂停',
}

const jobs = computed<JobView[]>(() => {
  return (status.value?.background_jobs || []).map((job) => {
    const detail = String(job.detail || '')
    const m = detail.match(/已处理\s*(\d+)\s*\/\s*(\d+)/)
    const total = m ? parseInt(m[2], 10) : 0
    const done = m ? parseInt(m[1], 10) : 0
    return {
      label: String(job.label || '后台任务'),
      state: String(job.state || ''),
      stateText: JOB_STATES[String(job.state || '')] || '未知',
      time: String(job.time || ''),
      detail,
      pct: m ? (total > 0 ? Math.min(100, Math.round((done / total) * 100)) : 0) : null,
      cancelable: ['running', 'queued', 'cancelling'].includes(String(job.state || '')),
    }
  })
})

const EVENTS_LABELS: Record<string, [string, string]> = {
  error: ['失败', 'err'],
  skipped: ['跳过', 'skip'],
  duplicate: ['重复', 'dup'],
}

function eventLabel(s: string | undefined): [string, string] {
  return EVENTS_LABELS[s || ''] || ['其他', 'oth']
}

function healthDot(status: string | undefined): string {
  return status === 'down' ? 'down' : status === 'ok' ? 'ok' : 'warn'
}

const lastImage = computed(() => {
  const it = status.value?.last_image
  if (!it || !it.time) return null
  return [it.time, it.channel, it.path].filter(Boolean).join(' · ')
})

/* ── 刷新与轮询 ── */
function formatClock(): string {
  return new Intl.DateTimeFormat('zh-CN', { hour: '2-digit', minute: '2-digit', hour12: false }).format(new Date(nowTick.value))
}

const refreshLabel = computed(() => {
  const s = refreshState.value
  if (s === 'loading') return '刷新中'
  if (s === 'failed') return `失败，${formatClock()} 后重试`
  return `${formatClock()} 后刷新`
})

async function loadStatus(manual = false): Promise<void> {
  if (refreshState.value === 'loading') return
  if (!manual && document.hidden) {
    scheduleRefresh(5000)
    return
  }
  refreshState.value = 'loading'
  try {
    const data = await fetchDashboard()
    status.value = data.status
    backups.value = data.backups || []
    if (data.csrf) session.csrf = data.csrf
    refreshFailures.value = 0
    loadError.value = ''
  } catch (error) {
    if (error instanceof HttpError && error.status === 401) {
      session.clear()
      location.assign('/admin/login?expired=1')
      return
    }
    refreshFailures.value += 1
    refreshState.value = 'failed'
    if (loading.value) loadError.value = error instanceof Error ? error.message : '状态读取失败'
  } finally {
    loading.value = false
    if (refreshState.value !== 'failed') refreshState.value = 'idle'
    const delay = refreshState.value === 'failed'
      ? Math.min(30000, 5000 * Math.pow(2, Math.min(refreshFailures.value, 3)))
      : 15000
    nextRefreshAt.value = Date.now() + delay
    scheduleRefresh(delay)
  }
}

function scheduleRefresh(delay: number): void {
  if (refreshTimer !== null) window.clearTimeout(refreshTimer)
  nextRefreshAt.value = Date.now() + delay
  refreshTimer = window.setTimeout(() => {
    refreshTimer = null
    void loadStatus(false)
  }, delay)
}

/* ── 快捷操作 / 恢复备份 / 取消任务 ── */
const ACTIONS: { group: string; items: { action: string; label: string }[] }[] = [
  { group: '日常运维', items: [
    { action: 'resolve_channels', label: '解析频道' },
    { action: 'retry_errors', label: '重试失败' },
    { action: 'test_notify', label: '测试通知' },
    { action: 'daily_report', label: '发送日报' },
  ] },
  { group: '存储维护', items: [
    { action: 'run_maintenance', label: '立即维护' },
    { action: 'rebuild_orphan_index', label: '重建孤儿索引' },
    { action: 'generate_thumbs', label: '生成缩略图' },
    { action: 'repair_thumbs', label: '修复缩略图' },
  ] },
]

const ACTION_MESSAGES: Record<string, string> = {
  test_notify: '测试通知已发送。',
  daily_report: '日报已发送。',
  resolve_channels: '已开始重新解析频道。',
  retry_errors: '已开始重试最近失败任务。',
  run_maintenance: '已开始执行数据库维护。',
  rebuild_orphan_index: '已开始重建孤儿索引（后台执行）。',
  rebuild_dhash: '已开始重建感知哈希索引（pHash+dHash，后台执行）。',
  scan_similar: '已开始扫描相似图（后台执行）。',
  run_cleanup: '已开始立即清理磁盘（后台执行）。',
}

async function doAction(action: string): Promise<void> {
  if (busyAction.value) return
  busyAction.value = action
  try {
    await adminPost('/admin/action', { csrf: session.csrf, action })
    notify.ok(ACTION_MESSAGES[action] || '操作已提交。')
    await loadStatus(true)
  } catch (error) {
    notify.error(error instanceof Error ? error.message : '操作失败')
  } finally {
    busyAction.value = ''
  }
}

async function doRestore(): Promise<void> {
  if (!restoreBackupName.value) return
  if (!(await confirmDanger(`恢复备份 ${restoreBackupName.value} 后将覆盖当前配置，确认继续？`))) return
  busyAction.value = 'restore'
  try {
    await restoreBackup(restoreBackupName.value)
    notify.ok('配置备份已恢复并应用。')
    await loadStatus(true)
  } catch (error) {
    notify.error(error instanceof Error ? error.message : '恢复失败')
  } finally {
    busyAction.value = ''
  }
}

async function doCancel(label: string): Promise<void> {
  if (!(await confirmDanger(`确定取消任务「${label}」？`))) return
  try {
    await cancelTask(label)
    notify.ok('任务已提交取消。')
    await loadStatus(true)
  } catch (error) {
    notify.error(error instanceof Error ? error.message : '取消失败')
  }
}

async function onGpuRetry(): Promise<void> {
  await retryGpu()
  notify.ok('已重新探测 GPU。')
  await loadStatus(true)
}

const CARD_TARGETS: Record<string, string> = {
  today_failed: '#recent-errors',
  today_duplicate: '#recent-errors',
  today_skipped: '#recent-errors',
  monitored_channels: '/admin/categories',
  total_images: '/gallery',
  total_size: '/gallery',
  database_size: '/admin/export',
  database_backups: '/admin/export',
}

function onCardClick(name: string): void {
  const target = CARD_TARGETS[name]
  if (!target) return
  if (target.startsWith('/')) {
    location.href = target
    return
  }
  const el = document.querySelector(target)
  if (!el) return
  el.classList.add('flash-target')
  el.scrollIntoView({ behavior: 'smooth', block: 'start' })
  window.setTimeout(() => el.classList.remove('flash-target'), 1600)
}

onMounted(() => {
  if (session.csrf === '') void session.load()
  // 时钟自更新用 setTimeout 链（守卫测试全仓禁止定时器批处理，setTimeout 天然串行）
  const tickClock = (): void => {
    nowTick.value = Date.now()
    clockTimer = window.setTimeout(tickClock, 1000)
  }
  clockTimer = window.setTimeout(tickClock, 1000)
  void loadStatus(true)
})

onBeforeUnmount(() => {
  if (refreshTimer !== null) window.clearTimeout(refreshTimer)
  if (clockTimer !== null) window.clearTimeout(clockTimer)
})
</script>

<template>
  <section class="dashboard" id="overview" aria-labelledby="overview-title">
    <div class="dashboard-head">
      <div>
        <span class="eyebrow">OVERVIEW</span>
        <div class="heading-line">
          <h2 id="overview-title">运行状态</h2>
          <span class="status" :class="healthy ? 'on' : 'bad'" id="system-status" aria-live="polite"><i></i>{{ healthy ? '运行正常' : '需要检查' }}</span>
        </div>
      </div>
      <div class="status-tools">
        <span class="uptime" id="uptime">↻ 已运行 {{ status?.uptime || '-' }}</span>
        <button type="button" class="refresh-button" id="refresh-status" :class="{ loading: refreshState === 'loading', failed: refreshState === 'failed' }" title="立即刷新运行状态" @click="loadStatus(true)">
          <i aria-hidden="true">↻</i><span id="refresh-label">{{ refreshLabel }}</span>
        </button>
      </div>
    </div>

    <div class="quickhead">
      <div class="section-title">快捷操作</div>
      <div class="meta"><span>任务提交后在后台执行，不会阻塞采集。</span></div>
    </div>

    <div class="action-title">
      <div class="actions">
        <span v-for="group in ACTIONS" :key="group.group" class="action-group">
          <span class="action-group-label" aria-hidden="true">{{ group.group }}</span>
          <button
            v-for="item in group.items"
            :key="item.action"
            type="button"
            class="secondary"
            :disabled="busyAction !== ''"
            @click="doAction(item.action)"
          >{{ item.label }}</button>
        </span>
      </div>
    </div>

    <div class="cards cards-primary">
      <article class="ui-card" :class="telegramConnected ? 'good' : 'warn'" data-metric="telegram">
        <i aria-hidden="true">TG</i>
        <div><span>Telegram</span><strong>{{ telegramConnected ? '已连接' : '重连中' }}</strong><small></small></div>
      </article>

      <div class="metric-duo">
        <article class="ui-card good" data-metric="today_saved">
          <i aria-hidden="true">＋</i>
          <div><span>今日新增</span><strong><CountUp :value="Number(status?.today_saved || 0)" suffix=" 张" /></strong><small></small></div>
        </article>
        <article class="ui-card" :class="Number(status?.today_failed || 0) ? 'danger-card' : ''" data-metric="today_failed">
          <i aria-hidden="true">!</i>
          <div><span>今日失败</span><strong><CountUp :value="Number(status?.today_failed || 0)" suffix=" 条" /></strong><small></small></div>
        </article>
      </div>

      <div class="metric-duo">
        <article class="ui-card accent clickable" data-metric="total_images" role="button" tabindex="0" @click="onCardClick('total_images')" @keydown.enter.prevent="onCardClick('total_images')" @keydown.space.prevent="onCardClick('total_images')">
          <i aria-hidden="true">▧</i>
          <div><span>图库总量</span><strong><CountUp :value="Number(status?.total_images || 0)" suffix=" 张" /></strong><small></small></div>
        </article>
        <article class="ui-card clickable" data-metric="total_size" role="button" tabindex="0" @click="onCardClick('total_size')" @keydown.enter.prevent="onCardClick('total_size')" @keydown.space.prevent="onCardClick('total_size')">
          <i aria-hidden="true">◫</i>
          <div><span>图库容量</span><strong>{{ status?.total_size || '0 B' }}</strong><small></small></div>
        </article>
      </div>

      <article class="ui-card accent" data-metric="inference_backend">
        <i aria-hidden="true">⚡</i>
        <div>
          <span>推理设备</span>
          <strong>{{ inference.main }}</strong>
          <small :title="inference.title">{{ inference.detail }}</small>
          <SubmitButton v-if="inference.showRetry" kind="secondary" small class="gpu-retry" :action="onGpuRetry" title="清空冷却并重建 OpenVINO Core 后立即重探">重新探测 GPU</SubmitButton>
        </div>
      </article>
    </div>

    <div class="meters">
      <article class="ui-card" :class="memoryTone" data-metric="memory">
        <div class="meter-head"><span>容器内存水位</span><strong>{{ status?.memory || '-' }}</strong></div>
        <div class="metric-meter"><i :style="{ '--pct': memoryPct.toFixed(1) + '%' }"></i></div>
        <small>{{ status?.memory_percent != null ? `${Number(status.memory_percent).toFixed(1)}%${status.memory_limit ? ' / ' + status.memory_limit : ''}` : '' }}</small>
      </article>
      <article class="ui-card" :class="diskTone" data-metric="disk_free">
        <div class="meter-head"><span>磁盘余量</span><strong>{{ status?.disk_free || '-' }}</strong></div>
        <div class="metric-meter free"><i :style="{ '--pct': diskUsedPct.toFixed(1) + '%' }"></i></div>
        <small>{{ status?.disk_free_percent != null ? `剩余 ${Number(status.disk_free_percent).toFixed(1)}%` : '' }}</small>
      </article>
    </div>

    <div class="cards cards-secondary">
      <article class="ui-card clickable" data-metric="today_duplicate" role="button" tabindex="0" @click="onCardClick('today_duplicate')" @keydown.enter.prevent="onCardClick('today_duplicate')">
        <i aria-hidden="true">≈</i>
        <div><span>今日重复</span><strong><CountUp :value="Number(status?.today_duplicate || 0)" suffix=" 张" /></strong><small></small></div>
      </article>
      <article class="ui-card clickable" data-metric="today_skipped" role="button" tabindex="0" @click="onCardClick('today_skipped')" @keydown.enter.prevent="onCardClick('today_skipped')">
        <i aria-hidden="true">↷</i>
        <div><span>今日跳过</span><strong><CountUp :value="Number(status?.today_skipped || 0)" suffix=" 条" /></strong><small></small></div>
      </article>
      <article class="ui-card accent clickable" data-metric="monitored_channels" role="button" tabindex="0" @click="onCardClick('monitored_channels')" @keydown.enter.prevent="onCardClick('monitored_channels')">
        <i aria-hidden="true">◎</i>
        <div><span>监控频道</span><strong><CountUp :value="Number(status?.monitored_channels || 0)" suffix=" 个" /></strong><small></small></div>
      </article>
      <article class="ui-card clickable" data-metric="database_size" role="button" tabindex="0" @click="onCardClick('database_size')" @keydown.enter.prevent="onCardClick('database_size')">
        <i aria-hidden="true">DB</i>
        <div><span>数据库大小</span><strong>{{ status?.database_size || '0 B' }}</strong><small></small></div>
      </article>
      <article class="ui-card clickable" data-metric="database_backups" role="button" tabindex="0" @click="onCardClick('database_backups')" @keydown.enter.prevent="onCardClick('database_backups')">
        <i aria-hidden="true">↺</i>
        <div><span>数据库备份</span><strong><CountUp :value="Number(status?.database_backups || 0)" suffix=" 份" /></strong><small></small></div>
      </article>
    </div>

    <p class="last-image" :class="{ muted: !lastImage }" id="last-image">
      <b>最近入库</b> <span>{{ lastImage || '尚无入库图片' }}</span>
    </p>

    <div v-if="backups.length" class="backup-panel">
      <div><b>配置备份</b><small>恢复前会再备份一次当前配置</small></div>
      <form class="restore" @submit.prevent="doRestore">
        <label class="sr-only" for="backup-select">选择配置备份</label>
        <select id="backup-select" v-model="restoreBackupName" required>
          <option value="" disabled>选择配置备份</option>
          <option v-for="name in backups" :key="name" :value="name">{{ name }}</option>
        </select>
        <button type="submit" class="warning" :disabled="busyAction === 'restore'">{{ busyAction === 'restore' ? '恢复中…' : '恢复配置备份' }}</button>
      </form>
    </div>

    <div v-if="loadError" class="notice error" role="alert"><span aria-hidden="true">!</span><div><b>读取运行状态失败</b><p>{{ loadError }}</p></div></div>

    <div class="dashboard-grid">
      <section>
        <div class="subhead"><h3>最近错误</h3><span>最新记录</span></div>
        <ul class="errors" id="recent-errors">
          <li v-for="(row, i) in (status?.recent_errors || [])" :key="`e-${i}`" class="list-enter">
            <code>{{ row.time }}</code> · {{ row.reason || '未知错误' }}<small>频道 {{ row.channel_key }} / 消息 {{ row.message_id }}</small>
          </li>
          <li v-if="!(status?.recent_errors || []).length" class="muted">最近没有错误</li>
        </ul>
      </section>

      <section>
        <div class="subhead"><h3>最近处理记录</h3><span>失败 / 跳过 / 重复</span></div>
        <ul class="errors events" id="recent-events">
          <li v-for="(row, i) in (status?.recent_events || [])" :key="`v-${i}`" :class="`ev-${eventLabel(row.status)[1]}`" class="list-enter">
            <code>{{ row.time }}</code><span class="ev-badge">{{ eventLabel(row.status)[0] }}</span> {{ row.reason }}
            <small>频道 {{ row.channel_key }} / 消息 {{ row.message_id }}</small>
          </li>
          <li v-if="!(status?.recent_events || []).length" class="muted">暂无处理记录</li>
        </ul>
      </section>

      <section class="health-col">
        <div class="subhead"><h3>频道健康</h3><span>最后更新 / 今日入库</span></div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>频道</th><th>状态</th><th>今日</th></tr></thead>
            <tbody id="channel-health">
              <tr v-for="(row, i) in (status?.channel_health || [])" :key="`h-${i}`" :class="`h-${row.status || 'ok'}`">
                <td><span class="health-dot" :class="healthDot(row.status)"></span> {{ row.channel || '未知频道' }}</td>
                <td>{{ row.status_text || '' }}</td>
                <td class="num">{{ Number(row.today_count || 0).toLocaleString('zh-CN') }} 张</td>
              </tr>
              <tr v-if="!(status?.channel_health || []).length"><td colspan="3" class="muted">暂无频道数据</td></tr>
            </tbody>
          </table>
        </div>
      </section>

      <section>
        <div class="subhead"><h3>后台任务</h3><span>手动操作</span></div>
        <ul class="errors" id="background-jobs">
          <li v-for="job in jobs" :key="job.label + job.time" class="job-item" :class="`job-${job.state}`">
            <div class="job-head">
              <b>{{ job.label }}</b>
              <span class="job-badge">{{ job.stateText }}</span>
              <button v-if="job.cancelable" type="button" class="job-cancel-btn" @click="doCancel(job.label)">取消</button>
            </div>
            <div v-if="job.pct !== null" class="job-progress">
              <div class="job-bar"><i :style="{ '--pct': job.pct + '%' }"></i></div>
              <span class="job-pct">{{ job.pct }}%</span>
            </div>
            <small>{{ job.time }} · {{ job.detail }}</small>
          </li>
          <li v-if="!jobs.length" class="muted">暂无手动后台任务</li>
        </ul>
      </section>
    </div>

    <p v-if="loading" class="muted">加载中…</p>
  </section>
</template>
