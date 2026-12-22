import { beforeEach, describe, expect, it, vi } from 'vitest'

/**
 * 控制台写请求 CSRF 注入回归（2026-12-23）。
 *
 * 背景：Vue 迁移后所有写请求把 `csrf: ''` 写死在调用点，后端 `_check_csrf`
 * 一律 400「页面已过期，请刷新后重试。」→ 回收站删除/恢复、清空、快捷操作、
 * 保存分类等写操作全部静默失败。契约：
 *   1. 写请求提交前先取当前会话 csrf（/admin/session），表单字段携带该值；
 *   2. 后端以 400/403 拒绝（令牌过期）时失效缓存、重取并重试一次；
 *   3. 调用点传入的 csrf 字段被忽略（不再出现空串）。
 */
vi.mock('../src/api/http', () => ({
  httpRequest: vi.fn(),
  HttpError: class HttpError extends Error {
    status: number
    constructor(message: string, status: number) {
      super(message)
      this.name = 'HttpError'
      this.status = status
    }
  },
}))

import { httpRequest, HttpError } from '../src/api/http'
import { adminPost, adminPostForm, decideSimilar, invalidateCsrf } from '../src/api/admin'

const req = vi.mocked(httpRequest)
const HttpErrorCtor = HttpError as unknown as new (message: string, status: number) => Error

function parseForm(body: unknown): URLSearchParams {
  return new URLSearchParams(String(body ?? ''))
}

describe('admin 写请求 CSRF 注入', () => {
  beforeEach(() => {
    req.mockReset()
    invalidateCsrf()
  })

  it('adminPost：先取 /admin/session 的 csrf，并写入表单字段', async () => {
    req.mockImplementation(async (url: string, opts) => {
      if (url === '/admin/session') return { authenticated: true, csrf: 'tok-1', version: 'v1' } as never
      const form = parseForm(opts?.body)
      expect(form.get('csrf')).toBe('tok-1')
      expect(form.get('action')).toBe('test_notify')
      return { ok: true } as never
    })
    const res = await adminPost('/admin/action', { action: 'test_notify' })
    expect(res).toEqual({ ok: true })
    expect(req).toHaveBeenCalledTimes(2)
  })

  it('adminPostForm：请求体内不再出现空 csrf 覆盖真实令牌', async () => {
    req.mockImplementation(async (url: string, opts) => {
      if (url === '/admin/session') return { csrf: 'tok-2' } as never
      const form = parseForm(opts?.body)
      expect(form.getAll('csrf')).toEqual(['tok-2'])
      expect(form.getAll('ids')).toEqual(['11', '12'])
      expect(form.get('action')).toBe('purge-all')
      return { ok: true, purged: 2 } as never
    })
    const res = await decideSimilar('purge-all', [11, 12])
    expect(res).toMatchObject({ ok: true, purged: 2 })
  })

  it('令牌被后端以 400 拒绝：失效缓存、重取并重试一次', async () => {
    let sessionCalls = 0
    let postCalls = 0
    req.mockImplementation(async (url: string, opts) => {
      if (url === '/admin/session') {
        sessionCalls += 1
        return { csrf: sessionCalls === 1 ? 'stale' : 'fresh' } as never
      }
      postCalls += 1
      const form = parseForm(opts?.body)
      if (form.get('csrf') === 'stale') throw new HttpErrorCtor('页面已过期，请刷新后重试。', 400)
      expect(form.get('csrf')).toBe('fresh')
      return { ok: true } as never
    })
    const res = await adminPost('/admin/action', { action: 'run_maintenance' })
    expect(res).toEqual({ ok: true })
    expect(sessionCalls).toBe(2)
    expect(postCalls).toBe(2)
  })

  it('403 同样视为 CSRF 过期；401 不重试直接抛出', async () => {
    let postCalls = 0
    req.mockImplementation(async (url: string) => {
      if (url === '/admin/session') return { csrf: 'tok-3' } as never
      postCalls += 1
      if (postCalls === 1) throw new HttpErrorCtor('forbidden', 403)
      return { ok: true } as never
    })
    await expect(adminPost('/admin/action', { action: 'x' })).resolves.toEqual({ ok: true })
    expect(postCalls).toBe(2)

    req.mockReset()
    req.mockImplementation(async (url: string, opts) => {
      if (url === '/admin/session') return { csrf: 'tok-4' } as never
      void opts
      throw new HttpErrorCtor('登录已过期', 401)
    })
    await expect(adminPost('/admin/action', { action: 'x' })).rejects.toMatchObject({ status: 401 })
  })

  it('缓存命中：多写请求只取一次会话令牌', async () => {
    req.mockImplementation(async (url: string) => {
      if (url === '/admin/session') return { csrf: 'tok-5' } as never
      return { ok: true } as never
    })
    await adminPost('/admin/action', { action: 'a' })
    await adminPost('/admin/action', { action: 'b' })
    const sessionCalls = req.mock.calls.filter(([url]) => url === '/admin/session').length
    expect(sessionCalls).toBe(1)
  })
})
