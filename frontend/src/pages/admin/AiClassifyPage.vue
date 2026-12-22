<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import {
  adminPost,
  applyAiThresholds,
  evaluateAi,
  fetchAiClassify,
  fetchAiValidationSection,
  generateAiValidation,
  resetAiValidation,
  retryGpu,
  reviewAiSample,
  saveAiClassify,
  testAiImage,
  type AiClassifyPayload,
  type AiValidationItem,
  type AiValidationPayload,
} from '../../api/admin'
import { backendText } from '../../admin/format'
import AiCalibrationChart from '../../components/admin/AiCalibrationChart.vue'
import SubmitButton from '../../components/admin/SubmitButton.vue'
import CountUp from '../../components/admin/CountUp.vue'
import { confirmDanger } from '../../composables/useConfirm'
import { useNotifyStore } from '../../stores/notify'
import { useSessionStore } from '../../stores/session'

/**
 * AI 分类（/admin/ai-classify）：概览 / 标签配置 / 验证评估 三个页签。
 *
 * 动效（ui-motion skill）：
 *   - 14 毛毛虫标签：三页签下划线吸附弹簧约 350ms（过冲 ≤8%），前沿在前 60% 走完、后沿从 37% 追；
 *   - 86 环形进度：人工验证进度环 stroke-dashoffset 过渡 + 数字滚动，完成时 1→1.08→1 弹一下；
 *   - 29 折线画出来：校准曲线（AiCalibrationChart）；
 *   - 15 骨架屏/淡入：复核样本卡片 300ms 淡入（不做 32 依次浮现：需要立刻看清）；
 *   - 04 提交按钮三连变：保存配置 / 单图诊断 / 评估重算；
 *   - 96 确认：删除分类数据重新识别 / 重置验证集 / 删除标签 / 应用阈值建议。
 * 快捷键 1=符合 2=不符合 s=跳过，仅在「验证评估」页签激活时响应（与旧 admin-ai.js 同）。
 */
const notify = useNotifyStore()
const session = useSessionStore()

type Pane = 'overview' | 'labels' | 'validation'
const TABS: { key: Pane; label: string }[] = [
  { key: 'overview', label: '概览' },
  { key: 'labels', label: '标签配置' },
  { key: 'validation', label: '验证评估' },
]

const pane = ref<Pane>('overview')
const data = ref<AiClassifyPayload | null>(null)
const loading = ref(true)
const loadError = ref('')
const validation = ref<AiValidationPayload>({})
const validationItem = ref<AiValidationItem | null>(null)
const validationLabel = ref('')
const validationBusy = ref(false)
const validationMessage = ref('')
const validationError = ref('')
const genPoll = ref<number | null>(null)

/* 标签页签下划线（毛毛虫） */
const tabBarRef = ref<HTMLElement | null>(null)
const tabRefs = ref<HTMLButtonElement[]>([])
const indicator = reactive({ left: 0, width: 0, ready: false })

function measureIndicator(): void {
  const idx = TABS.findIndex((t) => t.key === pane.value)
  const el = tabRefs.value[idx]
  const bar = tabBarRef.value
  if (!el || !bar) return
  const rect = el.getBoundingClientRect()
  const barRect = bar.getBoundingClientRect()
  indicator.left = rect.left - barRect.left + bar.scrollLeft
  indicator.width = rect.width
  indicator.ready = true
}

function selectPane(key: Pane): void {
  pane.value = key
  try {
    const h = key === 'overview' ? '' : '#' + key
    history.replaceState(null, '', location.pathname + location.search + h)
  } catch {
    /* 隐私模式忽略 */
  }
}

watch(pane, async () => {
  await Promise.resolve()
  measureIndicator()
})

/* ── 概览：任务/队列/小时分布 ── */
const aiResult = computed(() => (data.value?.status || {}) as Record<string, unknown>)
const queue = computed(() => (aiResult.value.queue || null) as Record<string, unknown> | null)
const resRunning = computed(() => !!aiResult.value.running)
const resScanned = computed(() => Number(aiResult.value.scanned || 0))
const resTotal = computed(() => Number(aiResult.value.total || 0))
const resPct = computed(() => Math.max(0, Math.min(100, Number(aiResult.value.pct || 0))))
const rawDetail = computed(() => String(aiResult.value.detail || '').trim())
const rawTime = computed(() => String(aiResult.value.time || '').trim())
const hasRun = computed(() => resScanned.value > 0 || (rawTime.value !== '' && rawTime.value !== '-') || (rawDetail.value !== '' && rawDetail.value !== '尚未运行'))
const resDetail = computed(() => {
  if (resRunning.value) {
    return resTotal.value ? `执行中：已分类 ${resScanned.value}/${resTotal.value} 张（${resPct.value}%）` : `执行中：已处理 ${resScanned.value} 张`
  }
  return rawDetail.value && rawDetail.value !== '尚未运行' ? rawDetail.value : '暂无运行中任务'
})
const resTime = computed(() => rawTime.value || '-')

const telemetry = computed(() => {
  const r = aiResult.value
  if (resRunning.value || hasRun.value) {
    return `本次任务：平均 ${Number(r.avg_ms || 0).toFixed(0)} ms · P95 ${Number(r.p95_ms || 0).toFixed(0)} ms · 无命中 ${Number(r.no_hits || 0)} · 失败 ${Number(r.failures || 0)} · 峰值内存 ${(Number(r.peak_memory || 0) / 1024 / 1024).toFixed(1)} MB`
  }
  return '本次任务暂无统计（下方为近 24 小时汇总）'
})

const metrics24 = computed(() => data.value?.metrics24 || {})
const hourly = computed(() => metrics24.value.hourly || [])
const hourlyMax = computed(() => Math.max(1, ...hourly.value.map((x) => Number(x.scanned || 0))))
const telemetry24 = computed(() => {
  const m = metrics24.value
  const redis = data.value?.redis || {}
  const badge = redis.ok ? 'Redis 正常' : `Redis 降级（${Number(redis.degraded_count || 0)} 次 · ${redis.last_degraded || '-'}）`
  return `24小时：${Number(m.runs || 0)} 次任务 · ${Number(m.scanned || 0)} 张 · 平均 ${Number(m.avg_ms || 0).toFixed(0)} ms · P50 ${Number(m.p50_ms || 0).toFixed(0)} ms · P95峰值 ${Number(m.p95_ms || 0).toFixed(0)} ms · 失败 ${Number(m.failures || 0)} · 无命中 ${Number(m.no_hits || 0)} · ${badge}`
})

const queueView = computed(() => {
  const q = queue.value
  if (!q) return null
  const state = q.paused ? '已暂停' : (q.reason ? '等待资源' : '已启用')
  const nextRetry = q.next_retry as number | undefined
  const nextText = nextRetry ? new Date(nextRetry * 1000).toLocaleString('zh-CN', { hour12: false }) : '无计划重试'
  const counts = [
    ['pending', '待处理'],
    ['retry_waiting', '等待重试'],
    ['retry_due', '已到重试时间'],
    ['missing', '原图缺失'],
    ['failed', '推理失败'],
  ]
    .map(([key, label]) => `${label} ${Number(q[key] || 0)}`)
    .join(' · ')
  const backend = { 'ov-gpu': '核显 GPU（OpenVINO）', 'ort-cpu': 'CPU（onnxruntime）' }[String(q.backend || '')] || '尚未加载模型'
  return {
    state,
    counts,
    detail: String(q.reason || '新图自动入队，成功记录不重复推理'),
    backend,
    nextText,
    error: String(q.last_error || '无'),
  }
})

const modelDiag = computed(() => {
  const models = data.value?.inference_models || {}
  return Object.keys(models)
    .sort()
    .map((name) => {
      const info = models[name] || {}
      const cd = Number(info.cooldown_remaining || 0)
      return { name, text: `${name} · ${backendText(info.backend)}${cd ? `（GPU 冷却 ${cd} 秒）` : ''}` }
    })
})

/* ── 标签配置（表单状态） ── */
interface LabelRow {
  name: string
  prompt: string
  threshold: string
}

const form = reactive({
  enabled: true,
  keywords: '',
  modelEnabled: false,
  modelPath: '',
  modelMaxTags: 3,
  labels: [] as LabelRow[],
  newName: '',
  newPrompt: '',
  newThreshold: '',
})

function loadForm(cfg: Record<string, unknown>): void {
  const model = (cfg.model || {}) as Record<string, unknown>
  const strict = (model.strict_thresholds || {}) as Record<string, unknown>
  form.enabled = cfg.enabled !== false
  form.keywords = (Array.isArray(cfg.keywords) ? cfg.keywords : [])
    .filter((k) => k && typeof k === 'object')
    .map((k) => `${(k as { keyword?: string }).keyword || ''}:${(k as { tag?: string }).tag || ''}`)
    .join('\n')
  form.modelEnabled = !!model.enabled
  form.modelPath = String(model.model_path || '')
  form.modelMaxTags = Math.max(1, Math.min(8, Number(model.max_tags_per_image || 3)))
  const labels = Array.isArray(cfg.labels) ? cfg.labels : []
  form.labels = labels
    .filter((it) => it && typeof it === 'object' && String((it as { name?: string }).name || '').trim())
    .map((it) => {
      const obj = it as { name?: string; prompt?: string }
      const n = String(obj.name || '').trim()
      return { name: n, prompt: String(obj.prompt || '').trim(), threshold: strict[n] !== undefined && strict[n] !== null ? String(strict[n]) : '' }
    })
  form.newName = ''
  form.newPrompt = ''
  form.newThreshold = ''
}

const labelCount = computed(() => form.labels.length + (form.newName.trim() ? 1 : 0))
const strictCount = computed(() => form.labels.filter((l) => l.threshold.trim() !== '').length + (form.newName.trim() && form.newThreshold.trim() ? 1 : 0))

/* ── 验证评估 ── */

const GEN_POLL_MS = 2000

function applyValidation(payload: { validation?: AiValidationPayload; item?: AiValidationItem | null; label?: string }): void {
  if (payload.validation) validation.value = payload.validation
  if (payload.item !== undefined) validationItem.value = payload.item
  if (payload.label !== undefined) validationLabel.value = payload.label
}

const labelStats = computed(() => (validation.value.label_stats || []).map((x) => ({
  label: String(x.label || ''),
  reviewed: Number(x.reviewed || 0),
  total: Number(x.total || 0),
  positive: Number(x.positive || 0),
})))

const pending = computed(() => Number(validation.value.pending || 0))
const totalReview = computed(() => Number(validation.value.total || 0))
const reviewed = computed(() => Number(validation.value.reviewed || 0))
const progressPct = computed(() => (totalReview.value ? Math.round((reviewed.value / totalReview.value) * 100) : 0))
const generation = computed(() => (validation.value.generation || {}) as { running?: boolean; done?: number; total?: number; error?: string })
const generationRunning = computed(() => !!generation.value.running)
const scarceCount = computed(() => labelStats.value.filter((x) => x.positive < 10).length)

const generateButton = computed(() => {
  if (generationRunning.value) {
    const g = generation.value
    return { text: g.total ? `分层候选生成中 ${g.done || 0}/${g.total}` : '正在准备分层候选', disabled: true }
  }
  if (pending.value) return { text: `先完成当前 ${pending.value} 张`, disabled: true }
  if (totalReview.value) return { text: `生成第 ${Number(validation.value.rounds || 1) + 1} 轮分层候选（高频 + ${scarceCount.value} 个稀缺标签）`, disabled: false }
  return { text: '生成第一轮验证候选', disabled: false }
})

const feedback = computed(() => {
  if (validationMessage.value) return { kind: 'success', text: validationMessage.value }
  if (validationError.value) return { kind: 'error', text: validationError.value }
  if (generationRunning.value) {
    const g = generation.value
    return { kind: 'success', text: `正在后台分析候选：${g.total ? `${g.done || 0}/${g.total}` : '正在准备样本池'}` }
  }
  if (generation.value.error) return { kind: 'error', text: String(generation.value.error) }
  return null
})

const SOURCE_NAMES: Record<string, string> = {
  high_score_candidate: '高分命中样本',
  boundary_candidate: '阈值附近样本',
  hard_negative_candidate: '阈值下方难例',
  model_positive_candidate: '模型命中样本',
  contrast_candidate: '对照负样本',
  discovery_candidate: '待发现样本',
  historical_tag_candidate: '历史标签样本',
}

const reviewSuggestion = computed(() => {
  const it = validationItem.value
  if (!it) return ''
  return SOURCE_NAMES[String(it.source || '')] || (
    it.suggested === true ? '模型命中样本' : it.suggested === false ? '未命中候选' : '待发现样本'
  )
})

const ringCircumference = 2 * Math.PI * 26
const ringDash = computed(() => {
  const c = ringCircumference
  return `${(c * progressPct.value) / 100} ${c}`
})

function scheduleGenPoll(): void {
  if (genPoll.value !== null) window.clearTimeout(genPoll.value)
  genPoll.value = window.setTimeout(async () => {
    genPoll.value = null
    try {
      const d = await fetchAiValidationSection(validationLabel.value)
      applyValidation(d)
      if (d.validation?.generation?.running) scheduleGenPoll()
    } catch {
      /* 轮询失败下次再试 */
    }
  }, GEN_POLL_MS)
}

async function refreshValidation(label = validationLabel.value, after = 0): Promise<void> {
  validationBusy.value = true
  validationMessage.value = ''
  validationError.value = ''
  try {
    const d = await fetchAiValidationSection(label, after)
    applyValidation(d)
    try {
      history.replaceState(null, '', '/admin/ai-classify' + (label ? `?label=${encodeURIComponent(label)}` : '') + '#validation')
    } catch {
      /* 忽略 */
    }
  } catch (error) {
    validationError.value = error instanceof Error ? error.message : '刷新验证区失败'
  } finally {
    validationBusy.value = false
  }
}

async function review(expected: number): Promise<void> {
  const it = validationItem.value
  if (!it || validationBusy.value) return
  validationBusy.value = true
  validationMessage.value = ''
  validationError.value = ''
  try {
    const d = await reviewAiSample({
      label: String(it.label || validationLabel.value),
      filter_label: validationLabel.value,
      image_id: Number(it.image_id || 0),
      expected,
    })
    if (!d.ok) throw new Error(d.error || '保存失败')
    applyValidation(d)
    validationMessage.value = d.message || '复核结果已保存。'
  } catch (error) {
    validationError.value = error instanceof Error ? error.message : '保存失败'
  } finally {
    validationBusy.value = false
  }
}

async function skip(): Promise<void> {
  const it = validationItem.value
  if (!it || validationBusy.value) return
  await refreshValidation(validationLabel.value, Number(it.image_id || 0))
  validationMessage.value = ''
}

async function generate(): Promise<void> {
  if (validationBusy.value || generateButton.value.disabled) return
  validationBusy.value = true
  validationMessage.value = ''
  validationError.value = ''
  try {
    const d = await generateAiValidation(validationLabel.value)
    if (!d.ok) throw new Error(d.error || '生成失败')
    applyValidation(d)
    validationMessage.value = d.message || '已开始在后台生成分层候选。'
    scheduleGenPoll()
  } catch (error) {
    validationError.value = error instanceof Error ? error.message : '生成失败'
  } finally {
    validationBusy.value = false
  }
}

async function resetValidation(): Promise<void> {
  if (validationBusy.value) return
  const ok = await confirmDanger(`将删除全部 ${reviewed.value} 条复核记录并重新生成第一轮候选（旧数据自动备份为 archive），确定继续？`, '重置')
  if (!ok) return
  validationBusy.value = true
  validationMessage.value = ''
  validationError.value = ''
  try {
    const d = await resetAiValidation()
    if (!d.ok) throw new Error(d.error || '重置失败')
    applyValidation(d)
    validationMessage.value = d.message || '验证集已重置。'
  } catch (error) {
    validationError.value = error instanceof Error ? error.message : '重置失败'
  } finally {
    validationBusy.value = false
  }
}

function onValidationFilter(event: Event): void {
  const label = (event.target as HTMLSelectElement).value
  void refreshValidation(label, 0)
}

/* ── 单图诊断 ── */
const testImageId = ref('')
const testBusy = ref(false)
const testResult = ref<Record<string, unknown> | null>(null)
const testError = ref('')

async function doTestImage(): Promise<void> {
  const id = Number(testImageId.value)
  if (!id || id < 1) {
    testError.value = '请输入有效的图片 ID'
    throw new Error(testError.value)
  }
  testBusy.value = true
  testError.value = ''
  try {
    const d = await testAiImage(id)
    if (!d.ok) throw new Error(d.error || '测试失败')
    testResult.value = (d.result || null) as Record<string, unknown> | null
  } catch (error) {
    testError.value = error instanceof Error ? error.message : '测试失败'
    throw error
  } finally {
    testBusy.value = false
  }
}

const testRows = computed(() => {
  const r = testResult.value
  if (!r) return []
  const scores = (r.scores || []) as { tag?: string; score?: number; threshold?: number; selected?: boolean; reason?: string }[]
  return scores.slice(0, 5).map((x) => ({
    tag: String(x.tag || ''),
    score: Number(x.score || 0).toFixed(4),
    threshold: Number(x.threshold || 0).toFixed(4),
    verdict: x.selected ? '命中' : String(x.reason || '未命中'),
  }))
})

/* ── 评估指标 ── */
const evaluation = computed(() => (data.value?.evaluation || {}) as Record<string, unknown>)
const evalRunning = computed(() => !!evaluation.value.running)
const evalText = computed(() => {
  const e = evaluation.value
  const v = validation.value
  if (evalRunning.value) {
    return `评估中：${Number(e.done || 0)}/${Number(e.total || 0)}` + (
      !e.force_rescore ? `（复用已有分数 ${Number(e.reused || 0)} · 重新识别 ${Number(e.computed || 0)}）` : '（强制全量重算）'
    )
  }
  const time = String(e.time || v.updated_at || '尚未运行')
  return `上次评估：${time}` + (e.time ? `（复用 ${Number(e.reused || 0)} · 重算 ${Number(e.computed || 0)}）` : '')
})

const metrics = computed(() => (validation.value.metrics || []) as import('../../api/admin').AiValidationMetric[])
const applicable = computed(() => Number(validation.value.applicable_thresholds || 0))
const forceRescore = ref(false)

async function doEvaluate(): Promise<void> {
  try {
    await evaluateAi(forceRescore.value)
    notify.ok('已启动指标重算。')
    await reload()
  } catch (error) {
    notify.error(error instanceof Error ? error.message : '启动评估失败')
    throw error
  }
}

async function doApplyThresholds(): Promise<void> {
  if (!applicable.value) return
  const ok = await confirmDanger(`仅应用样本充分、建议精确率至少 80%、召回率至少 25% 且 F0.5 明显提升的 ${applicable.value} 个阈值，确认继续？`, '应用')
  if (!ok) return
  try {
    const d = await applyAiThresholds()
    notify.ok(d.message || '可靠阈值建议已应用。')
    await reload()
  } catch (error) {
    notify.error(error instanceof Error ? error.message : '应用失败')
  }
}

/* ── 配置保存 / 标签删除 ── */
async function doSaveConfig(): Promise<void> {
  const pairs: [string, string][] = [['csrf', session.csrf], ['keywords', form.keywords], ['model_max_tags', String(form.modelMaxTags)]]
  if (form.enabled) pairs.push(['enabled', '1'])
  if (form.modelEnabled) pairs.push(['model_enabled', '1'])
  for (const row of form.labels) {
    pairs.push(['label_name', row.name])
    pairs.push(['label_prompt', row.prompt])
    pairs.push(['label_threshold', row.threshold])
  }
  if (form.newName.trim()) {
    pairs.push(['new_label_name', form.newName.trim()])
    pairs.push(['new_label_prompt', form.newPrompt.trim()])
    pairs.push(['new_label_threshold', form.newThreshold.trim()])
  }
  try {
    const res = await saveAiClassify(pairs)
    notify.ok(res.message || 'AI 分类配置已保存。')
    await reload()
  } catch (error) {
    notify.error(error instanceof Error ? error.message : '保存失败')
    throw error
  }
}

async function doDeleteLabel(label: string): Promise<void> {
  const ok = await confirmDanger(`确定删除标签「${label}」？已打该标签的图片不受影响，但后续不再识别该标签。`, '删除')
  if (!ok) return
  try {
    const res = await adminPost<{ ok: boolean; message?: string }>('/admin/ai-label/delete', { csrf: session.csrf, label })
    notify.ok(res.message || '标签已删除。')
    await reload()
  } catch (error) {
    notify.error(error instanceof Error ? error.message : '删除失败')
  }
}

async function doAction(action: string, confirmText?: string): Promise<void> {
  if (confirmText && !(await confirmDanger(confirmText))) return
  try {
    await adminPost('/admin/action', { csrf: session.csrf, action, from: 'aiclassify' })
    notify.ok('已提交，后台任务执行中。')
    await reload()
  } catch (error) {
    notify.error(error instanceof Error ? error.message : '操作失败')
  }
}

async function onGpuRetry(): Promise<void> {
  await retryGpu()
  notify.ok('已重新探测 GPU。')
  await reload()
}

async function reload(): Promise<void> {
  const keepPane = pane.value
  const label = validationLabel.value
  const d = await fetchAiClassify(label)
  data.value = d
  validation.value = d.validation
  validationItem.value = d.validation_item
  validationLabel.value = d.validation_label || label
  loadForm(d.cfg || {})
  pane.value = keepPane
}

/* ── 页签初始与快捷键 ── */
function initialPane(): Pane {
  const raw = (location.hash || '').replace('#', '')
  const h = raw === 'ai-validation' ? 'validation' : raw
  if (h === 'validation' || h === 'labels' || h === 'overview') return h
  return 'overview'
}

function onKeydown(event: KeyboardEvent): void {
  if (pane.value !== 'validation') return
  const target = event.target as HTMLElement | null
  if (target && /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName)) return
  if (validationBusy.value) return
  const k = event.key.toLowerCase()
  if (k === '1') void review(1)
  else if (k === '2') void review(0)
  else if (k === 's') void skip()
}

function onResize(): void {
  measureIndicator()
}

onMounted(async () => {
  pane.value = initialPane()
  window.addEventListener('keydown', onKeydown)
  window.addEventListener('resize', onResize)
  try {
    const d = await fetchAiClassify(pane.value === 'validation' ? (new URLSearchParams(location.search).get('label') || '') : '')
    data.value = d
    validation.value = d.validation
    validationItem.value = d.validation_item
    validationLabel.value = d.validation_label || ''
    loadForm(d.cfg || {})
    if (d.validation?.generation?.running) scheduleGenPoll()
  } catch (error) {
    loadError.value = error instanceof Error ? error.message : '读取 AI 分类配置失败'
  } finally {
    loading.value = false
    await Promise.resolve()
    requestAnimationFrame(measureIndicator)
  }
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKeydown)
  window.removeEventListener('resize', onResize)
  if (genPoll.value !== null) window.clearTimeout(genPoll.value)
})
</script>

<template>
  <div class="section-head">
    <div>
      <span class="eyebrow">AI</span>
      <h2>AI 自动分类</h2>
      <p>图像内容识别自动打标签，不移动文件、不改分类目录。</p>
    </div>
  </div>

  <div v-if="loadError" class="notice error" role="alert"><span aria-hidden="true">!</span><div><b>读取失败</b><p>{{ loadError }}</p></div></div>

  <div class="ai-tabs" role="group" aria-label="AI 分类功能区" ref="tabBarRef">
    <button
      v-for="(t, ti) in TABS"
      :key="t.key"
      :ref="(el) => { if (el) tabRefs[ti] = el as HTMLButtonElement }"
      type="button"
      class="ai-tab-btn"
      :class="{ active: pane === t.key }"
      :aria-pressed="pane === t.key ? 'true' : 'false'"
      @click="selectPane(t.key)"
    >{{ t.label }}</button>
    <span class="ai-tab-indicator" :class="{ ready: indicator.ready }" :style="{ '--left': indicator.left + 'px', '--w': indicator.width + 'px' }" aria-hidden="true"></span>
  </div>

  <div class="ai-pane" :class="{ active: pane === 'overview' }">
    <div class="ai-overview" aria-label="AI 分类配置概览">
      <article><span>本地 CLIP</span><strong>{{ form.modelEnabled ? '已启用' : '未启用' }}</strong><small>Chinese-CLIP · {{ backendText(data?.inference_backend) }}</small></article>
      <article><span>识别标签</span><strong>{{ labelCount }} 个</strong><small>每张最多 {{ form.modelMaxTags }} 个</small></article>
      <article><span>逐标签阈值</span><strong>{{ strictCount }} 个</strong><small>缺失标签用 0.42 兜底</small></article>
    </div>

    <div class="ai-overview" aria-label="推理设备实时状态">
      <template v-if="modelDiag.length">
        <small v-for="m in modelDiag" :key="m.name">{{ m.text }}</small>
      </template>
      <small v-else>推理模型尚未加载（懒加载：首批识别任务触发）</small>
      <SubmitButton kind="secondary" small class="gpu-retry" :action="onGpuRetry" title="清空冷却并重建 OpenVINO Core 后立即重探">重新探测 GPU</SubmitButton>
    </div>

    <section v-if="queueView" class="ai-queue-card">
      <h3>AI 队列：{{ queueView.state }}</h3>
      <p>{{ queueView.counts }}</p>
      <p>{{ queueView.detail }}<br>推理后端：{{ queueView.backend }}<br>下次重试：{{ queueView.nextText }}<br>最近失败原因：{{ queueView.error }}</p>
      <small>重试计数包含失败和缺失项；已暂停时不会执行到期任务。</small>
    </section>

    <div class="section-head task-output">
      <div>
        <span class="eyebrow">TASK</span>
        <h2>分类任务</h2>
        <p>{{ resDetail }}<br><small>时间：{{ resTime }}<br>{{ telemetry }}<br>{{ telemetry24 }}</small></p>
      </div>
      <div v-if="resRunning && resTotal" class="ui-progress progress-inline"><i :style="{ '--pct': resPct + '%' }"></i></div>
      <div v-if="hourly.length" class="hourly-chart">
        <span class="hourly-title">近 24 小时扫描量（每小时）</span>
        <div class="hour-bars">
          <div
            v-for="x in hourly"
            :key="String(x.h)"
            class="hour-cell"
            :class="{ dim: Number(x.scanned || 0) <= 0 }"
            :title="`${String(x.h || 0).padStart(2, '0')}:00 扫描 ${Number(x.scanned || 0)} 张`"
          >
            <i :style="{ '--barh': Math.max(2, Math.round((56 * Number(x.scanned || 0)) / hourlyMax)) + 'px' }"></i>
            <small>{{ String(x.h || 0).padStart(2, '0') }}</small>
          </div>
        </div>
      </div>
      <div class="rule-actions">
        <button type="button" class="btn primary" :disabled="resRunning" @click="doAction('ai_classify')">开始全库分类</button>
        <button v-if="resRunning" type="button" class="btn warning" @click="doAction('ai_classify_stop')">停止识别</button>
        <button type="button" class="btn" @click="doAction('rebuild_embeddings')">重建标签向量</button>
        <button type="button" class="btn danger" @click="doAction('reset_ai_classify', '将删除全部已分类数据并重新识别全库，确定执行？')">删除分类数据重新识别</button>
      </div>
    </div>
  </div>

  <form class="rule-row rule-new ai-config" @submit.prevent="doSaveConfig">
    <div class="ai-pane" :class="{ active: pane === 'labels' }">
      <div class="field check ai-f-full">
        <label class="check-label"><input v-model="form.enabled" type="checkbox" /> 启用 AI 自动分类</label>
      </div>

      <label class="field ai-f-full"><span>本地关键词规则（每行：关键词:标签，命中文件名 / 频道名自动打标签）</span>
        <textarea v-model="form.keywords" class="kw-text" rows="7" placeholder="cos:cosplay&#10;jk:jk&#10;丝袜:丝袜&#10;写真:写真"></textarea>
      </label>

      <div class="field ai-f-block"><label><b>本地 CLIP 模型（可选，ONNX · CPU 运行 · 识别服装/风格）</b></label></div>

      <div class="field check ai-f-200">
        <label class="check-label"><input v-model="form.modelEnabled" type="checkbox" /> 启用本地 CLIP</label>
      </div>

      <label class="field ai-f-model"><span>模型文件（部署时固定）</span>
        <input :value="form.modelPath" type="text" disabled placeholder="/data/model/cn_clip_visual.onnx" />
      </label>

      <label class="field ai-f-150"><span>每张最多标签</span>
        <input v-model.number="form.modelMaxTags" type="number" min="1" max="8" />
      </label>

      <div class="field ai-f-block"><label><b>标签管理（AI 输出标签，可增删改；点「保存配置」生效，新增 / 修改识别词后点「重建标签向量」）</b></label></div>

      <div class="field ai-table-wrap">
        <table class="ai-label-table ai-label-editor">
          <thead><tr><th>标签名</th><th>CLIP 识别词</th><th>严格阈值</th><th>操作</th></tr></thead>
          <tbody>
            <tr v-for="(row, ri) in form.labels" :key="row.name + ri">
              <td><input v-model="row.name" type="text" /></td>
              <td><textarea v-model="row.prompt" class="ai-prompt" rows="2" placeholder="使用具体中文描述，重建向量后生效"></textarea></td>
              <td><input v-model="row.threshold" class="ai-threshold" type="number" step="0.01" min="0" max="1" placeholder="阈值（缺失用 0.42）" /></td>
              <td><button type="button" class="btn danger" @click="doDeleteLabel(row.name)">删除</button></td>
            </tr>
            <tr>
              <td><input v-model="form.newName" type="text" placeholder="新标签名" /></td>
              <td><textarea v-model="form.newPrompt" class="ai-prompt" rows="2" placeholder="具体描述人物、服装、颜色与可见特征"></textarea></td>
              <td><input v-model="form.newThreshold" class="ai-threshold" type="number" step="0.01" min="0" max="1" placeholder="全局" /></td>
              <td><span class="ai-cell-hint">填这三格保存即新增</span></td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <div class="rule-actions flex-full">
      <SubmitButton kind="primary" :action="doSaveConfig">保存配置</SubmitButton>
    </div>
  </form>

  <div class="ai-pane" :class="{ active: pane === 'validation' }">
    <section class="ai-tools-grid">
      <div class="task-output">
        <span class="eyebrow">DIAGNOSE</span>
        <h2>单图识别诊断</h2>
        <p>输入图库图片 ID，显示 Top 5 分数、实际阈值和互斥/数量规则。</p>
        <form class="rule-actions" @submit.prevent="doTestImage">
          <input v-model="testImageId" name="image_id" type="number" min="1" required placeholder="图片 ID" />
          <SubmitButton kind="primary" :action="doTestImage">开始测试</SubmitButton>
        </form>
        <div v-if="testError" class="validation-feedback error" role="alert">{{ testError }}</div>
        <div v-if="testResult" class="task-output ai-diagnostic">
          <b>图片 #{{ testResult.image_id }}：{{ (testResult.tags as string[] | undefined)?.join('、') || '无命中' }}</b>
          <p>耗时 {{ Number(testResult.latency_ms || 0).toFixed(0) }} ms · {{ testResult.uncertain ? '低置信度，建议人工复核' : '置信度正常' }}</p>
          <table class="ai-label-table">
            <thead><tr><th>Top 5</th><th>分数</th><th>阈值</th><th>最终判断</th></tr></thead>
            <tbody>
              <tr v-for="r in testRows" :key="r.tag"><td>{{ r.tag }}</td><td>{{ r.score }}</td><td>{{ r.threshold }}</td><td>{{ r.verdict }}</td></tr>
            </tbody>
          </table>
        </div>
      </div>

      <div id="ai-validation" class="task-output ai-validation-panel" :class="{ 'is-loading': validationBusy }" :data-label="validationLabel" :data-generating="generationRunning ? 1 : 0">
        <div class="section-head ai-validation-head">
          <div>
            <span class="eyebrow">VALIDATION</span>
            <h2>人工验证集</h2>
            <p>人工结果用于计算指标和调整每个标签的识别阈值。</p>
          </div>
          <div class="ai-validation-progress" :class="{ 'done-ring': progressPct >= 100 }" :aria-label="`已完成 ${progressPct}%`">
            <svg class="ring" viewBox="0 0 64 64" aria-hidden="true">
              <circle class="ring-track" cx="32" cy="32" r="26" fill="none" stroke="var(--soft)" stroke-width="5" />
              <circle class="ring-fill" cx="32" cy="32" r="26" fill="none" stroke="var(--accent)" stroke-width="5" stroke-linecap="round" :stroke-dasharray="ringDash" transform="rotate(-90 32 32)" />
            </svg>
            <strong><CountUp :value="progressPct" suffix="%" :duration="800" /></strong>
            <span>复核进度</span>
          </div>
        </div>

        <div class="ai-validation-stats">
          <article><span>候选总数</span><strong>{{ totalReview }}</strong></article>
          <article><span>已经复核</span><strong>{{ reviewed }}</strong></article>
          <article><span>等待复核</span><strong>{{ pending }}</strong></article>
        </div>

        <div class="ai-validation-toolbar ui-form">
          <label for="ai-validation-label" class="sr-only">查看标签</label>
          <select id="ai-validation-label" :value="validationLabel" @change="onValidationFilter">
            <option value="">全部标签</option>
            <option v-for="s in labelStats" :key="s.label" :value="s.label">{{ s.label }}（{{ s.reviewed }}/{{ s.total }}）</option>
          </select>
          <button type="button" class="btn" :disabled="validationBusy || generateButton.disabled" @click="generate">{{ generateButton.text }}</button>
          <button type="button" class="btn danger" :disabled="validationBusy || generationRunning" @click="resetValidation">重置验证集重新开始</button>
        </div>

        <div v-if="feedback" class="validation-feedback" :class="feedback.kind" :role="feedback.kind === 'error' ? 'alert' : 'status'">{{ feedback.text }}</div>

        <div class="ai-validation-body" :class="{ 'ai-fade': !validationBusy }">
          <div v-if="!validationItem" class="ai-review-empty">
            <b>当前筛选下没有待复核样本</b>
            <p>可以切换标签，或重新生成验证候选。</p>
          </div>
          <div v-else class="ai-review-card ai-review-master">
            <figure class="ai-review-media">
              <div class="ai-review-frame"><img :src="`/images/${(validationItem.file_path || '').split('/').map(encodeURIComponent).join('/')}`" alt="待复核图片" /></div>
              <figcaption>图片 #{{ validationItem.image_id }}</figcaption>
            </figure>
            <div class="ai-review-content">
              <span class="ai-review-kicker">当前判断目标</span>
              <h3>{{ validationItem.label }}</h3>
              <dl class="ai-review-meta">
                <div><dt>候选来源</dt><dd>{{ reviewSuggestion }}</dd></div>
                <div><dt>操作方式</dt><dd>判断图片是否符合目标标签</dd></div>
              </dl>
              <div class="ai-review-actions">
                <button id="review-positive" type="button" class="btn primary" :disabled="validationBusy" @click="review(1)"><kbd>1</kbd> 符合标签</button>
                <button id="review-negative" type="button" class="btn" :disabled="validationBusy" @click="review(0)"><kbd>2</kbd> 不符合</button>
                <a id="review-skip" class="btn" href="#validation" @click.prevent="skip"><kbd>S</kbd> 暂时跳过</a>
              </div>
              <p class="ai-review-hint">支持键盘快捷键 1、2、S。操作后只更新此验证区。</p>
            </div>
          </div>
        </div>
      </div>
    </section>

    <div class="task-output ai-evaluation">
      <span class="eyebrow">EVALUATION</span>
      <h2>逐标签评估与阈值建议</h2>
      <p>{{ evalText }}。评估使用人工复核为正/负的样本按当前模型计算分数，得出各标签精确率/召回率与建议阈值；可信建议（每类至少 10 正 10 负、建议精确率≥80%、召回率≥25%、F0.5 提升）可一键应用。</p>
      <div class="evaluation-actions">
        <form class="rule-actions" @submit.prevent="doEvaluate">
          <label class="check-label small"><input v-model="forceRescore" type="checkbox" /> 强制重新识别全部样本分数（模型/识别词刚改动后勾选，较慢）</label>
          <SubmitButton kind="primary" :action="doEvaluate" :disabled="evalRunning">重新计算指标</SubmitButton>
        </form>
        <button v-if="applicable" type="button" class="btn" @click="doApplyThresholds">应用 {{ applicable }} 个可靠建议</button>
      </div>
      <div class="ai-table-wrap">
        <table class="ai-label-table">
          <thead><tr><th>标签 / 结论</th><th>样本分布</th><th>精确率</th><th>召回率</th><th>F1</th><th>F0.5</th><th>当前 → 建议阈值</th></tr></thead>
          <tbody>
            <template v-for="(m, mi) in metrics" :key="`m-${mi}`">
              <tr :class="`metric-${m.recommendation || 'collect'}`">
                <td>
                  <b>{{ m.label }}</b><small>{{ m.recommendation_text || '' }}</small>
                  <button v-if="(m.recommendation || 'collect') === 'collect'" type="button" class="btn small" :disabled="validationBusy" @click="generate">补充正负样本</button>
                </td>
                <td>{{ m.samples || 0 }}<small>正 {{ m.positive || 0 }} / 负 {{ m.negative || 0 }}</small></td>
                <template v-if="(m.recommendation || 'collect') === 'collect'">
                  <td>—</td><td>—</td><td>—</td><td>—</td>
                  <td>{{ Number(m.threshold || 0).toFixed(3) }}<small>样本不足，不应用</small></td>
                </template>
                <template v-else>
                  <td>{{ (Number(m.precision || 0) * 100).toFixed(0) }}%</td>
                  <td>{{ (Number(m.recall || 0) * 100).toFixed(0) }}%</td>
                  <td>{{ (Number(m.f1 || 0) * 100).toFixed(0) }}%</td>
                  <td>{{ (Number(m.f05 || 0) * 100).toFixed(0) }}%</td>
                  <td>{{ Number(m.threshold || 0).toFixed(3) }} → {{ Number(m.suggested_threshold || 0).toFixed(3) }}<small>建议 F0.5 {{ (Number(m.suggested_f05 || 0) * 100).toFixed(0) }}%</small></td>
                </template>
              </tr>
              <tr v-if="m.curve && m.curve.length" class="metric-curve-row">
                <td colspan="7">
                  <AiCalibrationChart :label="m.label || ''" :threshold="Number(m.threshold || 0.42)" :suggested="Number(m.suggested_threshold || m.threshold || 0.42)" :curve="m.curve" />
                </td>
              </tr>
            </template>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</template>
