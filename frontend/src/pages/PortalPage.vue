<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import UiTopbar from '../components/shell/UiTopbar.vue'
import { fetchHealth, fetchStatus, fetchTgSession } from '../api/portal'
import { HttpError } from '../api/http'

/**
 * 门户页（/）：DOM 契约与迁移前 app/index_html.py 逐字一致（id / class 不变），
 * 数据全部来自既有 JSON 端点 /api/health、/api/tg/session/info、/api/status。
 */

interface StatusLine {
  text: string
  tone: string
  hidden: boolean
}

interface OverviewItem {
  tone: string
  label: string
  value: string
}

interface CardStatus {
  tone: string
  text: string
  visible: boolean
}

const BACKEND_TEXT: Record<string, string> = {
  'ov-gpu': '核显 GPU（OpenVINO）',
  'ort-cpu': 'CPU（onnxruntime）',
}

const web = ref<StatusLine>({ text: '正在检测服务状态…', tone: '', hidden: false })
const inference = ref<StatusLine>({ text: '', tone: '', hidden: true })
const session = ref<StatusLine>({ text: '', tone: '', hidden: true })

const heroVisible = ref(false)
const heroLast = ref('–')

const loggedIn = ref(false)
const overview = reactive<Record<'total' | 'today' | 'ch' | 'tg', OverviewItem>>({
  total: { tone: '', label: '图库总量', value: '–' },
  today: { tone: '', label: '今日新增', value: '–' },
  ch: { tone: '', label: '监控频道', value: '–' },
  tg: { tone: '', label: '采集器连接', value: '–' },
})

const cards = reactive<Record<'gallery' | 'tg' | 'admin', CardStatus>>({
  gallery: { tone: '', text: '', visible: false },
  tg: { tone: '', text: '', visible: false },
  admin: { tone: '', text: '', visible: false },
})

const footerVisible = ref(false)
const footerText = ref('')

function setCardStatus(key: keyof typeof cards, tone: string, text: string): void {
  cards[key].tone = tone
  cards[key].text = text
  cards[key].visible = true
}

function setOverview(key: keyof typeof overview, tone: string, value: string): void {
  overview[key].tone = tone
  overview[key].value = value || '–'
}

function applyStatus(status: Record<string, unknown>): void {
  setCardStatus('admin', 'ok', '已登录')
  setCardStatus('gallery', 'ok', '已登录可浏览')
  loggedIn.value = true

  const tgConnected = !!status.telegram_connected
  const total = status.total_images
  const today = status.today_saved
  const channels = status.monitored_channels

  setOverview('total', 'ok', total != null ? `${String(total)} 张` : '–')
  setOverview('today', Number(today) > 0 ? 'ok' : '', today != null ? `${String(today)} 张` : '–')
  setOverview('ch', '', channels != null ? `${String(channels)} 个` : '–')
  setOverview('tg', tgConnected ? 'ok' : 'err', tgConnected ? '已连接' : '重连中')
  setCardStatus('tg', tgConnected ? 'ok' : 'warn', tgConnected ? '已连接' : '重连中')

  // Hero 只保留「最近入库」单一实时信号，统计口径归 overview 四格
  const lastImage = status.last_image as { time?: string } | null | undefined
  heroLast.value = lastImage && lastImage.time ? lastImage.time : '–'
  heroVisible.value = true

  const backend = status.inference_backend
  let inferText: string
  if (backend) inferText = BACKEND_TEXT[String(backend)] || '未知'
  else if (status.inference_gpu_available) inferText = '核显 GPU 就绪（空闲待机）'
  else inferText = '尚未加载模型'
  inference.value = {
    text: `服务状态：运行中 · 推理设备：${inferText}`,
    tone: 'ok',
    hidden: false,
  }

  if (total != null) {
    footerText.value = `TG 图库 · ${Number(total).toLocaleString()} 张`
    footerVisible.value = true
  }
}

function applyStatusError(error: unknown): void {
  if (error instanceof HttpError && error.status === 401) {
    setCardStatus('admin', '', '未登录')
    setCardStatus('gallery', '', '需登录后浏览')
    setCardStatus('tg', '', '扫码 / 手机号登录')
    return
  }
  setCardStatus('admin', 'err', '服务异常')
  setCardStatus('gallery', 'err', '服务异常')
}

onMounted(() => {
  fetchHealth().then(
    () => {
      web.value = { text: 'Web API 服务正常', tone: 'ok', hidden: false }
    },
    () => {
      web.value = { text: 'Web API 服务异常', tone: 'err', hidden: false }
    },
  )

  // 采集器会话信息：未登录或接口不可用时静默，不污染状态条
  fetchTgSession().then(
    (payload) => {
      if (!payload || payload.code !== 200 || !payload.data) return
      const data = payload.data
      const parts = [`会话目录: ${String(data.session_dir ?? '')}`]
      if (data.api_id) parts.unshift('API ID 已配置')
      if (data.api_hash_configured) parts.unshift('API Hash 已配置')
      session.value = {
        text: `采集器会话: ${parts.join(' | ')}`,
        tone: 'ok',
        hidden: false,
      }
    },
    () => {
      /* 静默 */
    },
  )

  fetchStatus().then(
    (payload) => {
      const snapshot = (payload && typeof payload === 'object' && 'data' in payload
        ? (payload as { data: Record<string, unknown> }).data
        : payload) as Record<string, unknown>
      applyStatus(snapshot || {})
    },
    (error: unknown) => applyStatusError(error),
  )
})
</script>

<template>
  <a href="#main-content" class="skip-link">跳到主要内容</a>
  <UiTopbar active="/" brand-name="TG 工具箱" />

  <main id="main-content" class="ui-portal">
    <section class="ui-hero">
      <h1 class="ui-hero-title">TG 图片采集中心</h1>
      <div id="heroStats" class="ui-hero-stats" :hidden="!heroVisible">
        <span id="hero-last" class="ui-chip">最近入库 {{ heroLast }}</span>
      </div>
      <div class="status-bar">
        <p id="status-web" class="status-line" :class="web.tone">{{ web.text }}</p>
        <p id="status-inference" class="status-line" :class="inference.tone" :hidden="inference.hidden">{{ inference.text }}</p>
        <p id="status-session" class="status-line" :class="session.tone" :hidden="session.hidden">{{ session.text }}</p>
      </div>
    </section>

    <div id="overview" class="overview rv-stagger" :hidden="!loggedIn">
      <div id="ov-total" class="ov-item" :class="overview.total.tone" style="--i:0">
        <span class="ov-dot"></span>
        <div class="ov-meta"><span>{{ overview.total.label }}</span><strong>{{ overview.total.value }}</strong></div>
      </div>
      <div id="ov-today" class="ov-item" :class="overview.today.tone" style="--i:1">
        <span class="ov-dot"></span>
        <div class="ov-meta"><span>{{ overview.today.label }}</span><strong>{{ overview.today.value }}</strong></div>
      </div>
      <div id="ov-ch" class="ov-item" :class="overview.ch.tone" style="--i:2">
        <span class="ov-dot"></span>
        <div class="ov-meta"><span>{{ overview.ch.label }}</span><strong>{{ overview.ch.value }}</strong></div>
      </div>
      <div id="ov-tg" class="ov-item" :class="overview.tg.tone" style="--i:3">
        <span class="ov-dot"></span>
        <div class="ov-meta"><span>{{ overview.tg.label }}</span><strong>{{ overview.tg.value }}</strong></div>
      </div>
    </div>
    <div id="overview-guest" class="overview guest" :hidden="loggedIn">
      <div class="ov-item">
        <span class="ov-dot"></span>
        <div class="ov-meta"><span>登录管理控制台后可查看运行统计</span><strong>当前为访客视图</strong></div>
        <a class="guest-login" href="/admin">立即登录控制台 →</a>
      </div>
    </div>

    <div class="cards rv-stagger">
      <a class="ui-card card hover-lift" href="/gallery" style="--i:4">
        <div class="card-icon gallery">&#x1F5BC;</div>
        <div class="card-body">
          <h2>图库画廊</h2>
          <p>浏览图库分类、随机图片展示与分类筛选</p>
          <span id="st-gallery" class="card-status" :class="cards.gallery.tone" :hidden="!cards.gallery.visible"><i></i><em>{{ cards.gallery.text }}</em></span>
        </div>
        <span class="card-arrow">→</span>
      </a>
      <a class="ui-card card hover-lift" href="/tg/login" style="--i:5">
        <div class="card-icon login">&#x2708;</div>
        <div class="card-body">
          <h2>TG 账号登录</h2>
          <p>扫码或手机号登录 Telegram，成功后自动切换采集器账号并重启生效</p>
          <span id="st-tg" class="card-status" :class="cards.tg.tone" :hidden="!cards.tg.visible"><i></i><em>{{ cards.tg.text }}</em></span>
        </div>
        <span class="card-arrow">→</span>
      </a>
      <a class="ui-card card hover-lift" href="/admin" style="--i:6">
        <div class="card-icon admin">&#x2699;</div>
        <div class="card-body">
          <h2>管理控制台</h2>
          <p>运行仪表盘、分类监控配置、公开 API 密钥与维护操作</p>
          <span id="st-admin" class="card-status" :class="cards.admin.tone" :hidden="!cards.admin.visible"><i></i><em>{{ cards.admin.text }}</em></span>
        </div>
        <span class="card-arrow">↗</span>
      </a>
    </div>

    <nav class="portal-links rv-stagger" aria-label="更多入口">
      <a href="/gallery?fav=1" style="--i:7"><i aria-hidden="true">★</i><b>我的收藏</b><span>只看标星图片</span></a>
      <a href="/gallery?untagged=1" style="--i:8"><i aria-hidden="true">🏷</i><b>未标注</b><span>待补 AI 标签</span></a>
      <a href="/admin/stats" style="--i:9"><i aria-hidden="true">📊</i><b>图库统计</b><span>分类与趋势</span></a>
      <a href="/admin/ai-classify" style="--i:10"><i aria-hidden="true">🤖</i><b>AI 分类</b><span>队列与人工复核</span></a>
      <a href="/admin/export" style="--i:11"><i aria-hidden="true">📦</i><b>数据导出</b><span>JSON / CSV 备份</span></a>
      <a href="/admin/similar" style="--i:12"><i aria-hidden="true">🔍</i><b>相似审核</b><span>重复图治理</span></a>
    </nav>
  </main>

  <footer id="portalFooter" class="ui-footer" :hidden="!footerVisible">{{ footerText }}</footer>
</template>
