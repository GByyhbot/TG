import { defineStore } from 'pinia'
import { ref } from 'vue'
import { fetchAdminSession } from '../api/admin'

/**
 * 控制台会话状态：CSRF 令牌 / 构建版本 / 是否已登录。
 *
 * CSRF 字段不被「写死」：后端令牌绑定会话（换登录即换令牌、进程重启即失效），
 * 所以每次写操作前都从 /admin/session 或 /admin/csrf 现取（startup 时取一次，失败时
 * 页面可以 refresh()）。本 store 只是缓存 + 状态入口。
 */
export const useSessionStore = defineStore('admin-session', () => {
  const authenticated = ref(false)
  const csrf = ref('')
  const version = ref('')
  const ready = ref(false)
  const loadError = ref('')

  async function load(): Promise<boolean> {
    try {
      const data = await fetchAdminSession()
      authenticated.value = !!data.authenticated
      csrf.value = data.csrf || ''
      version.value = data.version || ''
      loadError.value = ''
    } catch {
      authenticated.value = false
      csrf.value = ''
      loadError.value = '会话读取失败'
    } finally {
      ready.value = true
    }
    return authenticated.value
  }

  function clear(): void {
    authenticated.value = false
    csrf.value = ''
  }

  return { authenticated, csrf, version, ready, loadError, load, clear }
})
