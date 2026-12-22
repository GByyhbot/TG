<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref } from 'vue'
import { httpRequest } from '../api/http'

/**
 * TG 账号登录页（/tg/login）。
 *   - 两种登录方式（二维码 / 手机号）切换（skill 82）：整体 300ms ease-in-out，
 *     旧内容前 60% 淡出、新内容后 65% 淡入，共用字段不清空；
 *   - 二维码占位 200×200 骨架屏扫光（skill 15）；
 *   - 输错摇头 250ms（ui-shake 现状，skill 23 参数不升级）；
 *   - 两步验证密码小眼睛（skill 83：250ms 眨眼，逐字符 160ms 翻转为可见）。
 *
 * 数据接口 /api/tg/* 需管理员会话（403 时给出「请先登录控制台」提示）。
 * DOM id 与迁移前 login_html.py 逐字一致，供守卫测试与读屏语义沿用。
 */
interface ApiEnvelope<T> {
  code: number
  data?: T
  msg?: string
  detail?: string
}

const tab = ref<'qr' | 'phone'>('qr')
const msgText = ref('')
const msgTone = ref('')
const msgUrgent = ref(false)

const qrStatusText = ref('')
const qrStatusTone = ref('')
const qrStatusUrgent = ref(false)
const qrImage = ref('')
const qrBusy = ref(false)
const qrHint = ref('点击下方按钮获取二维码')
const qrHintTone = ref('')

const phoneHint = ref('')
const phoneHintTone = ref('')
const phoneHintUrgent = ref(false)
const phone = ref('')
const code = ref('')
const password = ref('')
const showPassword = ref(false)
const statusHint = ref('扫码或使用手机号登录')

const btnGetQrDisabled = ref(false)
const btnCancelQrVisible = ref(false)
const codeFieldVisible = ref(false)
const passwordFieldVisible = ref(false)
const btnVerifyVisible = ref(false)
const btnCancelPhoneVisible = ref(false)
const btnSendCodeVisible = ref(true)
const btnSendCodeDisabled = ref(false)
const btnVerifyDisabled = ref(false)

const phoneRef = ref<HTMLInputElement | null>(null)
const codeRef = ref<HTMLInputElement | null>(null)
const passwordRef = ref<HTMLInputElement | null>(null)

let loginId: string | null = null
let qrPoll: number | null = null
let qrTries = 0
let tabAnimTimer: number | null = null

/* ── 提示消息（role=alert / status 随紧急度切换） ── */
function setMsg(text: string, kind = ''): void {
  msgText.value = text
  msgTone.value = kind
  msgUrgent.value = kind === 'error'
}
function setQrStatus(text: string, kind = ''): void {
  qrStatusText.value = text
  qrStatusTone.value = kind
  qrStatusUrgent.value = kind === 'error'
}
function setPhoneHint(text: string, kind = ''): void {
  phoneHint.value = text
  phoneHintTone.value = kind
  phoneHintUrgent.value = kind === 'error'
}

/* ── API 调用（/api/tg/login/*；GET 带参数或 POST 表单） ── */
async function api<T>(path: string, params?: Record<string, string>, method?: 'GET' | 'POST'): Promise<ApiEnvelope<T>> {
  const isPost = method === 'POST' || params?._method === 'POST'
  const query = new URLSearchParams()
  const body = new URLSearchParams()
  if (params) {
    for (const [key, value] of Object.entries(params)) {
      if (key === '_method') continue
      if (isPost) body.append(key, value)
      else query.append(key, value)
    }
  }
  const url = path + (!isPost && query.toString() ? `?${query.toString()}` : '')
  return httpRequest<ApiEnvelope<T>>(url, {
    method: isPost ? 'POST' : 'GET',
    headers: isPost ? { 'Content-Type': 'application/x-www-form-urlencoded;charset=UTF-8' } : undefined,
    body: isPost ? body.toString() : undefined,
    timeout: 20000,
  })
}

function errText(error: unknown): string {
  if (error && typeof error === 'object' && 'message' in error) return String((error as { message: unknown }).message)
  return '请求失败，请重试'
}

/* ── 标签切换（skill 82：双面板交叉淡入 + 高度过渡） ── */
function switchTab(to: 'qr' | 'phone', keepTabFocus = false): void {
  if (tab.value === to) return
  const leavingQr = tab.value === 'qr' && to === 'phone'
  tab.value = to
  if (leavingQr) setMsg('')
  if (tabAnimTimer !== null) window.clearTimeout(tabAnimTimer)
  tabAnimTimer = window.setTimeout(() => {
    if (to === 'phone' && !keepTabFocus) phoneRef.value?.focus()
  }, 200)
}

function onTabKeys(event: KeyboardEvent): void {
  const key = event.key
  if (key !== 'ArrowLeft' && key !== 'ArrowRight' && key !== 'Home' && key !== 'End') return
  event.preventDefault()
  const to: 'qr' | 'phone' = key === 'ArrowRight' || key === 'End' ? 'phone' : 'qr'
  switchTab(to, true)
  nextTick(() => {
    document.getElementById(to === 'qr' ? 'tabQr' : 'tabPhone')?.focus()
  })
}

/* ── 二维码 ── */
function stopQrPolling(): void {
  if (qrPoll !== null) {
    window.clearTimeout(qrPoll)
    qrPoll = null
  }
}

function resetQrButtons(): void {
  btnCancelQrVisible.value = false
  btnGetQrDisabled.value = false
}

async function getQR(): Promise<void> {
  setMsg('正在生成二维码...')
  setQrStatus('')
  btnGetQrDisabled.value = true
  qrBusy.value = true
  qrImage.value = ''
  try {
    const d = await api<{ login_id: string; qr: string }>('/api/tg/login/qr')
    loginId = d.data?.login_id ?? null
    qrImage.value = d.data?.qr ?? ''
    qrBusy.value = false
    qrHint.value = ''
    btnCancelQrVisible.value = true
    setMsg('请使用 Telegram 客户端扫描二维码', 'success')
    setQrStatus('等待扫码...')
    startQrPolling()
  } catch (error) {
    setMsg(errText(error), 'error')
    qrBusy.value = false
    qrHint.value = '点击下方按钮获取二维码'
    btnGetQrDisabled.value = false
  }
}

async function pollQr(): Promise<void> {
  if (!loginId) return
  qrTries += 1
  if (qrTries > 150) {
    stopQrPolling()
    resetQrButtons()
    setQrStatus('二维码已过期', 'error')
    setMsg('二维码已过期，请重新获取', 'error')
    return
  }
  const d = await api<{ status: string; msg?: string; user?: string }>('/api/tg/login/qr/status', { login_id: loginId })
  const st = d.data?.status ?? ''
  if (st === 'success') {
    stopQrPolling()
    btnCancelQrVisible.value = false
    btnGetQrDisabled.value = false
    setQrStatus('登录成功！', 'success')
    setMsg('登录成功，采集器将自动重启并应用新账号', 'success')
    qrImage.value = ''
    qrBusy.value = false
    qrHint.value = '登录成功'
    qrHintTone.value = 'success'
    statusHint.value = d.data?.user || '已登录'
  } else if (st === 'expired') {
    stopQrPolling()
    resetQrButtons()
    setQrStatus('二维码已过期', 'error')
    setMsg('二维码已过期，请重新获取', 'error')
  } else if (st === 'error') {
    setQrStatus(d.data?.msg || '错误', 'error')
  }
}

function scheduleQrPoll(): void {
  stopQrPolling()
  const tick = async (): Promise<void> => {
    if (!loginId || document.hidden) {
      qrPoll = window.setTimeout(() => void tick(), 2000)
      return
    }
    try {
      await pollQr()
    } catch (error) {
      const status = (error as { status?: number } | null)?.status
      if (status === 401) {
        stopQrPolling()
        return
      }
      if (qrTries >= 3) setQrStatus(`登录状态读取失败：${errText(error)}`, 'error')
    }
    if (loginId) qrPoll = window.setTimeout(() => void tick(), 2000)
  }
  qrPoll = window.setTimeout(() => void tick(), 2000)
}

function startQrPolling(): void {
  stopQrPolling()
  qrTries = 0
  scheduleQrPoll()
}

async function cancelQR(): Promise<void> {
  stopQrPolling()
  if (loginId) {
    try {
      await api('/api/tg/login/cancel', { login_id: loginId, _method: 'POST' })
    } catch {
      /* 忽略取消失败 */
    }
  }
  loginId = null
  resetQrButtons()
  qrBusy.value = false
  qrImage.value = ''
  qrHint.value = '点击下方按钮获取二维码'
  qrHintTone.value = ''
  setQrStatus('')
  setMsg('已取消')
}

/* ── 手机号 ── */
async function sendCode(): Promise<void> {
  const value = phone.value.trim()
  if (!value) {
    setPhoneHint('请输入手机号码', 'error')
    return
  }
  btnSendCodeDisabled.value = true
  setPhoneHint('正在发送验证码...')
  try {
    const d = await api<{ login_id: string; phone: string }>('/api/tg/login/phone', { phone: value, _method: 'POST' })
    loginId = d.data?.login_id ?? null
    codeFieldVisible.value = true
    btnVerifyVisible.value = true
    btnCancelPhoneVisible.value = true
    btnSendCodeVisible.value = false
    setPhoneHint(`验证码已发送到 ${d.data?.phone ?? value}，请查收`, 'success')
    nextTick(() => codeRef.value?.focus())
  } catch (error) {
    setPhoneHint(errText(error), 'error')
    btnSendCodeDisabled.value = false
  }
}

async function verifyCode(): Promise<void> {
  const c = code.value.trim()
  const pwd = password.value.trim()
  if (!c) {
    setPhoneHint('请输入验证码', 'error')
    return
  }
  btnVerifyDisabled.value = true
  setPhoneHint('正在验证...')
  try {
    const params: Record<string, string> = { login_id: loginId ?? '', code: c, _method: 'POST' }
    if (pwd) params.password = pwd
    await api('/api/tg/login/verify', params)
    setPhoneHint('登录成功！', 'success')
    setMsg('登录成功，session 已保存', 'success')
    statusHint.value = '已登录'
    resetPhoneForm()
  } catch (error) {
    const text = errText(error)
    if (text.indexOf('两步验证密码') !== -1) {
      passwordFieldVisible.value = true
      setPhoneHint('需要两步验证密码，请输入后重试验证', 'error')
      btnVerifyDisabled.value = false
      nextTick(() => passwordRef.value?.focus())
    } else {
      setPhoneHint(text, 'error')
      btnVerifyDisabled.value = false
    }
  }
}

function resetPhoneForm(): void {
  loginId = null
  btnSendCodeVisible.value = true
  btnSendCodeDisabled.value = false
  codeFieldVisible.value = false
  passwordFieldVisible.value = false
  btnVerifyVisible.value = false
  btnCancelPhoneVisible.value = false
  code.value = ''
  password.value = ''
  showPassword.value = false
}

async function cancelPhone(): Promise<void> {
  if (loginId) {
    try {
      await api('/api/tg/login/cancel', { login_id: loginId, _method: 'POST' })
    } catch {
      /* 忽略取消失败 */
    }
  }
  resetPhoneForm()
  setPhoneHint('已取消')
}

const pwdChars = () => password.value.split('')

onBeforeUnmount(() => {
  stopQrPolling()
  if (tabAnimTimer !== null) window.clearTimeout(tabAnimTimer)
})
</script>

<template>
  <main class="shell ui-auth-shell">
    <div class="panel login-panel-enter">
      <button class="theme-toggle-btn" id="themeToggle" type="button" title="切换主题" aria-label="切换主题">🌙</button>
      <div class="brand">
        <div class="mark">TG</div>
        <div><h1>Telegram 登录</h1><p class="subtitle" id="statusHint">{{ statusHint }}</p></div>
      </div>

      <div class="tabs" role="tablist" aria-label="登录方式" @keydown="onTabKeys">
        <button
          id="tabQr"
          class="tab"
          :class="{ active: tab === 'qr' }"
          type="button"
          role="tab"
          :aria-selected="tab === 'qr' ? 'true' : 'false'"
          aria-controls="panelQr"
          :tabindex="tab === 'qr' ? 0 : -1"
          @click="switchTab('qr')"
        >扫码登录</button>
        <button
          id="tabPhone"
          class="tab"
          :class="{ active: tab === 'phone' }"
          type="button"
          role="tab"
          :aria-selected="tab === 'phone' ? 'true' : 'false'"
          aria-controls="panelPhone"
          :tabindex="tab === 'phone' ? 0 : -1"
          @click="switchTab('phone')"
        >手机号登录</button>
      </div>

      <div class="tab-stage" :class="{ 'show-phone': tab === 'phone' }">
        <div
          id="panelQr"
          class="tab-content"
          :class="{ active: tab === 'qr' }"
          role="tabpanel"
          aria-labelledby="tabQr"
          :hidden="tab !== 'qr'"
        >
          <div class="qr-wrap">
            <div id="qrImage">
              <div v-if="qrBusy" class="ui-skeleton qr-skeleton" aria-hidden="true"></div>
              <img v-else-if="qrImage" :src="qrImage" alt="登录二维码" />
              <p v-else class="hint" :class="qrHintTone">{{ qrHint }}</p>
            </div>
            <p
              id="qrStatus"
              class="qr-status"
              :class="qrStatusTone"
              :role="qrStatusUrgent ? 'alert' : 'status'"
              :aria-live="qrStatusUrgent ? 'assertive' : 'polite'"
            >{{ qrStatusText }}</p>
          </div>
          <button class="btn-primary" id="btnGetQr" type="button" :disabled="btnGetQrDisabled" @click="getQR">获取二维码</button>
          <p class="hint">若二维码不可用，请切换手机号登录</p>
          <button class="mt-2" id="btnCancelQr" type="button" :hidden="!btnCancelQrVisible" @click="cancelQR">取消登录</button>
        </div>

        <div
          id="panelPhone"
          class="tab-content"
          :class="{ active: tab === 'phone' }"
          role="tabpanel"
          aria-labelledby="tabPhone"
          :hidden="tab !== 'phone'"
        >
          <div class="field">
            <label for="phoneInput">手机号码</label>
            <input
              id="phoneInput"
              ref="phoneRef"
              v-model="phone"
              type="tel"
              placeholder="+86 13800138000"
              :autofocus="tab === 'phone'"
            />
          </div>
          <button class="btn-primary" id="btnSendCode" type="button" :disabled="btnSendCodeDisabled" :hidden="!btnSendCodeVisible" @click="sendCode">发送验证码</button>
          <div class="field mt-5" id="codeField" :hidden="!codeFieldVisible">
            <label for="codeInput">验证码</label>
            <input id="codeInput" ref="codeRef" v-model="code" type="text" placeholder="输入验证码" maxlength="8" inputmode="numeric" />
          </div>
          <div class="field" id="passwordField" :hidden="!passwordFieldVisible">
            <label for="passwordInput">两步验证密码（如已设置）</label>
            <div class="password-wrap">
              <input
                id="passwordInput"
                ref="passwordRef"
                v-model="password"
                :type="showPassword ? 'text' : 'password'"
                placeholder="输入两步验证密码"
                autocomplete="one-time-code"
              />
              <button
                class="eye-btn"
                :class="{ open: showPassword }"
                type="button"
                :aria-pressed="showPassword ? 'true' : 'false'"
                :aria-label="showPassword ? '隐藏两步验证密码' : '显示两步验证密码'"
                @click="showPassword = !showPassword"
              >
                <span class="eye-lid" aria-hidden="true"></span>
                <span class="eye-char" v-for="(ch, i) in pwdChars()" :key="i" :style="{ '--i': String(i) }">
                  <span class="eye-char-inner" :data-ch="showPassword ? ch : '•'"></span>
                </span>
                <span class="eye-dots" v-if="!password">••••••</span>
              </button>
            </div>
          </div>
          <button class="btn-primary" id="btnVerify" type="button" :disabled="btnVerifyDisabled" :hidden="!btnVerifyVisible" @click="verifyCode">验证登录</button>
          <button class="mt-2" id="btnCancelPhone" type="button" :hidden="!btnCancelPhoneVisible" @click="cancelPhone">取消</button>
          <p
            class="hint"
            id="phoneHint"
            :class="phoneHintTone"
            :role="phoneHintUrgent ? 'alert' : 'status'"
            :aria-live="phoneHintUrgent ? 'assertive' : 'polite'"
          >{{ phoneHint }}</p>
        </div>
      </div>

      <p
        class="hint"
        id="globalMsg"
        :class="msgTone"
        :role="msgUrgent ? 'alert' : 'status'"
        :aria-live="msgUrgent ? 'assertive' : 'polite'"
      >{{ msgText }}</p>
    </div>
    <div class="back-link"><a href="/gallery">返回图库</a> · <a href="/">返回门户</a></div>
    <p class="version">TG 图库 · 2026</p>
  </main>
</template>
