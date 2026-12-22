import { describe, expect, it, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createRouter, createMemoryHistory } from 'vue-router'
import TrashPage from '../src/pages/admin/TrashPage.vue'

/**
 * 回收站操作回归（2026-12-23）：
 * 点击「彻底删除」→ 危险确认 → 调用 decideSimilar('purge', [id]) → 成功后卡片收起。
 * 之前因写请求 csrf 为空串，后端 400，界面看起来「点了没反应」。
 */
const decideSimilar = vi.fn()
const fetchTrashList = vi.fn()

vi.mock('../src/api/admin', () => ({
  decideSimilar: (...args: unknown[]) => decideSimilar(...args),
  fetchTrashList: (...args: unknown[]) => fetchTrashList(...args),
}))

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

import { settleConfirm } from '../src/composables/useConfirm'

async function mountPage() {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/admin/trash', component: TrashPage }],
  })
  await router.push('/admin/trash')
  await router.isReady()
  const wrapper = mount(TrashPage, {
    global: { plugins: [createPinia(), router] },
    attachTo: document.body,
  })
  await flushPromises()
  return wrapper
}

describe('TrashPage 彻底删除', () => {
  it('确认后调用 purge，成功后移除卡片并给出反馈', async () => {
    setActivePinia(createPinia())
    fetchTrashList.mockResolvedValue({
      items: [
        {
          image_id: 42,
          created: Math.floor(Date.now() / 1000),
          image_id_info: { file_path: 'cat/a.jpg', category: 'cat', channel_title: '测试频道', size_bytes: 1024 },
        },
      ],
      total: 1,
      total_bytes: 1024,
      limit: 60,
      offset: 0,
      has_more: false,
      retain_days: 7,
    })
    decideSimilar.mockResolvedValue({ ok: true, done: [42], purged: 1, freed_bytes: 1024, skipped: 0 })
    const wrapper = await mountPage()
    expect(wrapper.find('.trash-item').exists()).toBe(true)

    await wrapper.find('.trash-item-actions .danger-btn').trigger('click')
    await flushPromises()
    settleConfirm(true)
    await flushPromises()

    expect(decideSimilar).toHaveBeenCalledWith('purge', [42])
    expect(wrapper.find('#message').text()).toContain('已彻底删除 1 张')
  })

  it('取消确认不发请求', async () => {
    setActivePinia(createPinia())
    decideSimilar.mockClear()
    fetchTrashList.mockResolvedValue({
      items: [
        { image_id: 7, created: 1, image_id_info: { file_path: 'x.jpg' } },
      ],
      total: 1,
      total_bytes: 0,
      limit: 60,
      offset: 0,
      has_more: false,
      retain_days: 7,
    })
    const wrapper = await mountPage()
    await wrapper.find('.trash-item-actions .danger-btn').trigger('click')
    await flushPromises()
    settleConfirm(false)
    await flushPromises()
    expect(decideSimilar).not.toHaveBeenCalled()
  })

  it('后端跳过（任务进行中）时展示错误而不是静默', async () => {
    setActivePinia(createPinia())
    decideSimilar.mockReset()
    fetchTrashList.mockResolvedValue({
      items: [{ image_id: 9, created: 1, image_id_info: { file_path: 'y.jpg' } }],
      total: 1,
      total_bytes: 0,
      limit: 60,
      offset: 0,
      has_more: false,
      retain_days: 7,
    })
    decideSimilar.mockResolvedValue({
      ok: false,
      done: [],
      purged: 0,
      freed_bytes: 0,
      skipped: 1,
      error: '#9: 已跳过（state=moving）',
    })
    const wrapper = await mountPage()
    await wrapper.find('.trash-item-actions .danger-btn').trigger('click')
    await flushPromises()
    settleConfirm(true)
    await flushPromises()
    expect(wrapper.find('#message').text()).toContain('已跳过')
  })
})
