import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createGalleryStore } from '../src/gallery/store'
import type { GalleryItem } from '../src/types/api'

/**
 * 图库状态与动作（对应 app/static/gallery.js 的闭包变量与函数）。
 *
 * 只钉迁移时最容易写丢的四条语义：卡片去重、空态文案、收藏乐观更新、
 * 删除必须先过确认弹窗（且走 danger 口径）。接口全部 stub，不碰真实数据。
 */

const api = vi.hoisted(() => ({
  fetchGallery: vi.fn(),
  fetchGalleryGroups: vi.fn(),
  fetchGalleryMeta: vi.fn(),
  fetchTags: vi.fn(),
  fetchAnalytics: vi.fn(),
  fetchRandomImage: vi.fn(),
  fetchMedia: vi.fn(),
  postFavorite: vi.fn(),
  postTags: vi.fn(),
  postDelete: vi.fn(),
}))

const confirm = vi.hoisted(() => ({ confirmDialog: vi.fn() }))
const toast = vi.hoisted(() => ({ notify: vi.fn() }))

vi.mock('../src/api/gallery', () => api)
vi.mock('../src/composables/useConfirm', () => confirm)
vi.mock('../src/composables/useToast', () => toast)

function item(partial: Partial<GalleryItem> & { id: number }): GalleryItem {
  return {
    file_id: `f${partial.id}`,
    category: '壁纸',
    channel: '壁纸',
    channel_key: 'wallpaper',
    filename: `a${partial.id}.jpg`,
    message_date: null,
    created_at: '2026-12-20 09:30:11',
    width: 1200,
    height: 800,
    size: 1024,
    url: `/images/${partial.id}?sig=1`,
    thumbnail_url: `/thumbs/${partial.id}?sig=1`,
    favorite: 0,
    tags: '',
    ...partial,
  }
}

beforeEach(() => {
  vi.clearAllMocks()
})

describe('loadImages', () => {
  it('首批结果写进 items，并标记已登录', async () => {
    api.fetchGallery.mockResolvedValue({ items: [item({ id: 1 }), item({ id: 2 })], pages: 1 })
    const store = createGalleryStore()

    await store.loadImages(true)

    expect(store.items.value.map((it) => it.id)).toEqual([1, 2])
    expect(store.auth.value).toBe('ok')
    expect(store.gridNotice.value).toBeNull()
  })

  it('同一 file_id 的重复卡片只渲染一次', async () => {
    api.fetchGallery.mockResolvedValue({
      items: [item({ id: 1, file_id: 'dup' }), item({ id: 2, file_id: 'dup' }), item({ id: 3 })],
      pages: 1,
    })
    const store = createGalleryStore()

    await store.loadImages(true)

    expect(store.items.value.map((it) => it.id)).toEqual([1, 3])
  })

  it('首批为空时给空态文案并停止续页', async () => {
    api.fetchGallery.mockResolvedValue({ items: [], pages: 0 })
    const store = createGalleryStore()

    await store.loadImages(true)

    expect(store.gridNotice.value?.kind).toBe('empty')
    expect(store.noMore.value).toBe(true)
    expect(store.footerHidden.value).toBe(true)
  })

  it('请求失败时给可读的错误文案，不吞掉异常', async () => {
    api.fetchGallery.mockRejectedValue(new Error('网络错误，请检查连接'))
    const store = createGalleryStore()

    await store.loadImages(true)

    expect(store.gridNotice.value).toEqual({ kind: 'plain', text: '加载失败: 网络错误，请检查连接' })
    expect(store.loadMoreText.value).toBe('加载失败，重试')
  })

  it('过期响应被丢弃：切分类后旧请求晚到也不写进 items', async () => {
    // 原 tests/gallery_race.cjs 的意图：requestId 让晚到的旧响应整条作废，
    // 且旧请求的收尾不得把新请求的 loading 标志清掉。
    const pending: Array<(value: unknown) => void> = []
    api.fetchGallery.mockImplementation(() => new Promise((resolve) => { pending.push(resolve) }))
    const store = createGalleryStore()

    const stale = store.loadImages(true)
    const fresh = store.loadImages(true)
    expect(pending).toHaveLength(2)

    pending[1]({ items: [item({ id: 2 })], pages: 1 })
    await fresh
    expect(store.loading.value).toBe(false)

    pending[0]({ items: [item({ id: 1 })], pages: 1 })
    await stale

    expect(store.items.value.map((it) => it.id)).toEqual([2])
    expect(store.loading.value).toBe(false)
  })
})

describe('toggleFavorite', () => {
  it('接口成功后才改本地状态', async () => {
    api.postFavorite.mockResolvedValue({ ok: true })
    const store = createGalleryStore()
    const target = item({ id: 7 })

    await store.toggleFavorite(target)

    expect(api.postFavorite).toHaveBeenCalledWith(7, 1)
    expect(target.favorite).toBe(1)
  })

  it('接口失败时状态不变，只提示', async () => {
    api.postFavorite.mockRejectedValue(new Error('操作失败'))
    const store = createGalleryStore()
    const target = item({ id: 7 })

    await store.toggleFavorite(target)

    expect(target.favorite).toBe(0)
    expect(toast.notify).toHaveBeenCalledWith('操作失败: 操作失败', 'error')
  })
})

describe('deleteSelected', () => {
  it('取消确认时不发删除请求', async () => {
    confirm.confirmDialog.mockResolvedValue(false)
    const store = createGalleryStore()
    store.addSelIds([1, 2])

    await store.deleteSelected()

    expect(api.postDelete).not.toHaveBeenCalled()
  })

  it('确认后走 danger 弹窗并按后端成功清单移除卡片', async () => {
    confirm.confirmDialog.mockResolvedValue(true)
    api.postDelete.mockResolvedValue({ data: { ok: [1], failed: [2] } })
    const store = createGalleryStore()
    store.items.value = [item({ id: 1 }), item({ id: 2 })]
    store.addSelIds([1, 2])

    await store.deleteSelected()

    expect(confirm.confirmDialog).toHaveBeenCalledWith(
      expect.stringContaining('确定删除选中的 2 张图片？'),
      { danger: true },
    )
    expect(api.postDelete).toHaveBeenCalledWith([1, 2])
    expect(store.items.value.map((it) => it.id)).toEqual([2])
    expect(toast.notify).toHaveBeenCalledWith('已删除 1 张，失败 1 张', 'success')
  })

  it('没有选中任何图片时既不弹窗也不请求', async () => {
    const store = createGalleryStore()

    await store.deleteSelected()

    expect(confirm.confirmDialog).not.toHaveBeenCalled()
    expect(api.postDelete).not.toHaveBeenCalled()
  })
})

describe('选择模式', () => {
  it('进入选择模式时给 body 挂 sel-mode，退出时清空选中', () => {
    const store = createGalleryStore()
    store.setSelMode(true)
    store.addSelIds([1, 2])
    expect(document.body.classList.contains('sel-mode')).toBe(true)

    store.setSelMode(false)
    expect(document.body.classList.contains('sel-mode')).toBe(false)
    expect(store.selIds.value.size).toBe(0)
  })

  it('选中数量文案跟着选中集合走', () => {
    const store = createGalleryStore()
    expect(store.selCountText.value).toBe('已选 0 张')
    store.addSelIds([1, 2, 3])
    expect(store.selCountText.value).toBe('已选 3 张')
  })
})
