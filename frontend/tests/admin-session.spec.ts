import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { useSessionStore } from '../src/stores/session'

/**
 * 会话 store（/admin/session 的缓存）：登录后才允许进控制台路由，读失败时清空状态。
 * 路由守卫 beforeEach 依赖 session.load() 的返回值（见 src/router/index.ts）。
 */

vi.mock('../src/api/admin', () => ({
  fetchAdminSession: vi.fn(),
}))

import { fetchAdminSession } from '../src/api/admin'

const mocked = vi.mocked(fetchAdminSession)

describe('useSessionStore', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    mocked.mockReset()
  })

  it('已登录：写入 authenticated / csrf / version', async () => {
    mocked.mockResolvedValue({ authenticated: true, csrf: 'tok-1', version: 'v1' })
    const store = useSessionStore()
    const ok = await store.load()
    expect(ok).toBe(true)
    expect(store.authenticated).toBe(true)
    expect(store.csrf).toBe('tok-1')
    expect(store.version).toBe('v1')
    expect(store.ready).toBe(true)
  })

  it('未登录：authenticated=false，仍标记 ready', async () => {
    mocked.mockResolvedValue({ authenticated: false, csrf: '', version: 'v1' })
    const store = useSessionStore()
    expect(await store.load()).toBe(false)
    expect(store.ready).toBe(true)
  })

  it('读取失败：清空状态并记录 loadError', async () => {
    mocked.mockRejectedValue(new Error('boom'))
    const store = useSessionStore()
    expect(await store.load()).toBe(false)
    expect(store.authenticated).toBe(false)
    expect(store.csrf).toBe('')
    expect(store.loadError).toBe('会话读取失败')
    expect(store.ready).toBe(true)
  })

  it('clear() 清掉登录态但保留 ready', async () => {
    mocked.mockResolvedValue({ authenticated: true, csrf: 'tok-1', version: 'v1' })
    const store = useSessionStore()
    await store.load()
    store.clear()
    expect(store.authenticated).toBe(false)
    expect(store.csrf).toBe('')
    expect(store.ready).toBe(true)
  })
})
