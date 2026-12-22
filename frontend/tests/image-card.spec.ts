import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import ImageCard from '../src/components/gallery/ImageCard.vue'
import { GALLERY_KEY, createGalleryStore } from '../src/gallery/store'
import type { GalleryItem } from '../src/types/api'

/**
 * 图片卡片 DOM 契约（对应 app/static/gallery.js 的 renderItems + 被删除的
 * tests/test_gallery_html.py 里的模板属性断言）。
 *
 * 重点：<img> 的 src 不走响应式绑定（签名过期后的恢复流程会被重渲染打断），
 * 悬浮层的标签 / 收藏按钮必须 stop 传播（否则点收藏会顺手打开灯箱）。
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

function item(partial: Partial<GalleryItem> = {}): GalleryItem {
  return {
    id: 7,
    file_id: 'f7',
    category: '壁纸',
    channel: '壁纸',
    channel_key: 'wallpaper',
    filename: 'a7.jpg',
    message_date: null,
    created_at: '2026-12-20 09:30:11',
    width: 1200,
    height: 800,
    size: 2048,
    url: '/images/7?sig=1',
    thumbnail_url: '/thumbs/7?sig=1',
    favorite: 0,
    tags: '风景, 人像',
    ...partial,
  }
}

function mountCard(overrides: Partial<GalleryItem> = {}) {
  const store = createGalleryStore()
  const wrapper = mount(ImageCard, {
    props: { item: item(overrides), selected: false },
    global: { provide: { [GALLERY_KEY as symbol]: store } },
  })
  return { store, wrapper }
}

beforeEach(() => {
  vi.clearAllMocks()
  api.fetchMedia.mockRejectedValue(new Error('测试里不刷新签名'))
})

describe('ImageCard', () => {
  it('卡片根节点保留 data-id / role / tabindex / aria-label 契约', () => {
    const { wrapper } = mountCard()
    const card = wrapper.find('.image-card')

    expect(card.attributes('data-id')).toBe('7')
    expect(card.attributes('role')).toBe('button')
    expect(card.attributes('tabindex')).toBe('0')
    expect(card.attributes('aria-label')).toBe('a7.jpg')
  })

  it('挂载时把缩略图地址写进 img（相对化，签名保留在 query）', () => {
    const { wrapper } = mountCard()
    expect(wrapper.find('img').attributes('src')).toBe('/thumbs/7?sig=1')
  })

  it('收藏态与选中态走 class，不改 DOM 结构', () => {
    const { wrapper } = mountCard({ favorite: 1 })
    expect(wrapper.find('.image-card').classes()).toContain('faved')
    expect(wrapper.find('.fav-btn').classes()).toContain('on')
    expect(wrapper.find('.fav-btn').text()).toBe('★')
  })

  it('悬浮层给出尺寸 · 频道 · 时间与标签', () => {
    const { wrapper } = mountCard()
    expect(wrapper.find('.card-meta').text()).toBe('1200×800 · 壁纸 · 2026-12-20 09:30')
    expect(wrapper.findAll('.card-tag').map((tag) => tag.text())).toEqual(['风景', '人像'])
  })

  it('点收藏按钮只走收藏接口，不顺带打开灯箱', async () => {
    api.postFavorite.mockResolvedValue({ ok: true })
    const { store, wrapper } = mountCard()

    await wrapper.find('.fav-btn').trigger('click')

    expect(api.postFavorite).toHaveBeenCalledWith(7, 1)
    expect(store.lightboxOpen.value).toBe(false)
  })

  it('点标签按标签筛选，不打开灯箱', async () => {
    const { store, wrapper } = mountCard()

    await wrapper.find('.card-tag').trigger('click')

    expect(store.searchInput.value).toBe('风景')
    expect(store.lightboxOpen.value).toBe(false)
  })

  it('选择模式下点卡片只切换选中', async () => {
    const { store, wrapper } = mountCard()
    store.selMode.value = true

    await wrapper.find('.image-card').trigger('click')

    expect(store.selIds.value.has(7)).toBe(true)
    expect(store.lightboxOpen.value).toBe(false)
  })

  it('非选择模式下点卡片打开灯箱', async () => {
    const { store, wrapper } = mountCard()
    store.items.value = [item()]

    await wrapper.find('.image-card').trigger('click')

    expect(store.lightboxOpen.value).toBe(true)
  })

  it('键盘 Enter / 空格与点击等价', async () => {
    const { store, wrapper } = mountCard()
    store.items.value = [item()]

    await wrapper.find('.image-card').trigger('keydown', { key: 'Enter' })

    expect(store.lightboxOpen.value).toBe(true)
  })
})
