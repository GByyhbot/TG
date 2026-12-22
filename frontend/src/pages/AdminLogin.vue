<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { adminPost } from '../api/admin'
import { HttpError } from '../api/http'
import { useSessionStore } from '../stores/session'

/**
 * 控制台登录页（/admin/login）。
 *   - 登录卡片 300ms 淡入 + 上移 8px（foundations 进场，非弹窗）；
 *   - 错误提示沿用 ui-shake 250ms（视觉冻结，skill 23 参数不升级）；
 *   - 429 锁定倒计时整位翻动 220ms（foundations 数字翻动，不做连续滚动）。
 *   - 成功后按 ?next= 回跳原页面（默认 /admin）。
 * 表单是真实 <form method="post" action="/admin/login">，但提交走 fetch（JSON 模式）
 * 以便在不刷新整页的情况下展示 429 与字段错误；失败时 `aria-invalid` 双字段标记。
 */
const router = useRouter()
const session = useSessionStore()

const username = ref('')
const password = ref('')
const errorText = ref('')
const errorShow = ref(false)
const submitting = ref(false)
const lockRemaining = ref(0)
const expired = ref(false)
const nextPath = ref('/admin')

let lockTick: number | null = null

const lockText = computed(() => (lockRemaining.value > 0 ? `${lockRemaining.value} 秒后可重试` : ''))

function showError(message: string): void {
  errorText.value = message
  errorShow.value = false
  // 重新触发 ui-shake：先摘掉 .show 再挂上
  window.setTimeout(() => {
    errorShow.value = true
  }, 16)
}

function startLock(seconds: number): void {
  lockRemaining.value = Math.max(1, seconds)
  if (lockTick !== null) window.clearTimeout(lockTick)
  const tick = (): void => {
    lockRemaining.value = Math.max(0, lockRemaining.value - 1)
    if (lockRemaining.value <= 0) {
      lockTick = null
      return
    }
    lockTick = window.setTimeout(tick, 1000)
  }
  lockTick = window.setTimeout(tick, 1000)
}

async function submit(): Promise<void> {
  if (submitting.value) return
  if (!username.value.trim() || !password.value) {
    showError('请输入用户名和密码。')
    return
  }
  submitting.value = true
  try {
    await adminPost<{ ok: boolean; error?: string; redirect?: string }>('/admin/login', {
      username: username.value,
      password: password.value,
    })
    await session.load()
    const target = nextPath.value && nextPath.value.startsWith('/admin') ? nextPath.value : '/admin'
    await router.replace(target)
  } catch (error) {
    if (error instanceof HttpError && error.status === 429) {
      const retry = Number((error as HttpError & { retryAfter?: number }).retryAfter) || 300
      startLock(retry)
      showError('登录尝试过于频繁，请 5 分钟后再试。')
    } else if (error instanceof HttpError) {
      showError(error.message || '用户名或密码错误，请重试。')
    } else {
      showError('登录失败，请稍后重试。')
    }
  } finally {
    submitting.value = false
  }
}

onMounted(() => {
  // auth.css 的登录页规则全挂在 body.admin-login 作用域下（旧 login_html 输出带这个类）。
  // 现在 admin.html 被 9 个控制台页与登录页共用，body 不能写死类名，按路由挂/摘。
  document.body.classList.add('admin-login')
  const query = new URLSearchParams(location.search)
  expired.value = query.get('expired') === '1'
  nextPath.value = query.get('next') || '/admin'
  if (session.authenticated) void router.replace('/admin')
  if (expired.value) showError('登录已过期，请重新登录。')
})

onBeforeUnmount(() => {
  document.body.classList.remove('admin-login')
})
</script>

<template>
  <main class="ui-card login-card ui-auth-shell login-enter">
    <button type="button" class="theme-toggle" id="theme-toggle" aria-label="切换深浅主题"><span aria-hidden="true">🌙</span></button>
    <div class="brand">
      <div class="brand-mark">TG</div>
      <div>
        <h1>TG 图库控制台</h1>
        <p>采集状态、分类规则与维护操作集中管理</p>
      </div>
    </div>
    <form method="post" action="/admin/login" autocomplete="on" novalidate @submit.prevent="submit">
      <div class="field">
        <label for="username">用户名</label>
        <input
          id="username"
          v-model="username"
          name="username"
          type="text"
          autocomplete="username"
          required
          autofocus
          :aria-invalid="errorShow ? 'true' : undefined"
          :aria-describedby="errorShow ? 'error' : undefined"
        />
      </div>
      <div class="field">
        <label for="password">密码</label>
        <input
          id="password"
          v-model="password"
          name="password"
          type="password"
          autocomplete="current-password"
          required
          :aria-invalid="errorShow ? 'true' : undefined"
          :aria-describedby="errorShow ? 'error' : undefined"
        />
      </div>
      <button class="btn" type="submit" :disabled="submitting">{{ submitting ? '登录中…' : '登 录' }}</button>
      <div class="error" :class="{ show: errorShow }" id="error" role="alert">
        {{ errorText }}<template v-if="lockRemaining > 0"> · {{ lockText }}</template>
      </div>
    </form>
    <div class="foot"><a href="/">返回门户</a></div>
  </main>
</template>
