import { computed, inject, reactive, ref, type InjectionKey } from 'vue'
import * as api from '../api/gallery'
import { mediaUrl } from './media'
import { fmtBytes, parseTags } from './format'
import { notify } from '../composables/useToast'
import { confirmDialog } from '../composables/useConfirm'
import type { CategoryStat, GalleryGroup, GalleryItem, TagStat } from '../types/api'

/**
 * 图库页状态与动作（对应 app/static/gallery.js 的全部闭包变量 + 函数）。
 *
 * 保留的关键语义：
 *   - 翻页/切分类用 requestId + AbortController 丢弃过期响应；
 *   - 卡片按 file_id||id 去重，重复页不重复渲染；
 *   - 空态 / 错误态 / 未登录态三种网格文案；
 *   - 批量操作用 allSettled，如实汇报成功/失败数量；
 *   - 筛选状态同步 URL（history.replaceState），刷新/分享不丢状态。
 * 与旧实现的唯一有意差异：批量「添加标签」显式用 set 模式（旧代码在
 * 「批量删除 → 取消 → 批量添加」时会把上一次遗留的 remove 模式带进去）。
 */

const PAGE_SIZE = 60

export interface GalleryFilters {
  channel: string
  minW: string
  maxW: string
  minH: string
  maxH: string
  ratio: string
  dateFrom: string
  dateTo: string
}

export type GridNoticeKind = 'plain' | 'empty' | 'login'

export interface GridNotice {
  kind: GridNoticeKind
  text: string
}

export interface FilterChip {
  key: string
  label: string
}

export interface SelectOption {
  value: string
  label: string
}

export type AlbumStateKind = 'loading' | 'ready' | 'empty' | 'error'

export interface AlbumState {
  kind: AlbumStateKind
  text: string
}

export type AuthState = 'unknown' | 'ok' | 'no'

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error ?? '')
}

function isAbort(error: unknown): boolean {
  return error instanceof Error && error.name === 'AbortError'
}

export function createGalleryStore() {
  /* ── 筛选与分页 ── */
  const categories = ref<CategoryStat[]>([])
  const tabsReady = ref(false)
  const currentCat = ref('')
  const favOnly = ref(false)
  const untaggedOnly = ref(false)
  const currentTags = ref<string[]>([])
  const searchInput = ref('')
  const currentSearch = ref('')
  const filters = reactive<GalleryFilters>({
    channel: '',
    minW: '',
    maxW: '',
    minH: '',
    maxH: '',
    ratio: '',
    dateFrom: '',
    dateTo: '',
  })
  const channelOptions = ref<SelectOption[]>([])
  const dateMin = ref('')
  const dateMax = ref('')
  const filterPanelOpen = ref(false)

  const items = ref<GalleryItem[]>([])
  const totalPages = ref(0)
  const currentPage = ref(1)
  const loading = ref(false)
  const noMore = ref(false)
  const footerHidden = ref(true)
  const loadMoreDisabled = ref(false)
  const loadMoreText = ref('加载更多')
  const gridProgress = ref('')
  const gridNotice = ref<GridNotice | null>({ kind: 'plain', text: '正在加载分类...' })
  const auth = ref<AuthState>('unknown')

  const tagList = ref<TagStat[]>([])
  const tagBarOpen = ref(false)

  /* ── 相册视图 ── */
  const view = ref<'grid' | 'album'>('grid')
  const albumGroups = ref<GalleryGroup[]>([])
  const albumState = ref<AlbumState>({ kind: 'loading', text: '' })

  /* ── 批量选择 ── */
  const selMode = ref(false)
  const selIds = ref<Set<number>>(new Set())
  const selFavBusy = ref(false)
  const selDeleteBusy = ref(false)

  /* ── 灯箱 ── */
  const lightboxOpen = ref(false)
  const lightboxIdx = ref(-1)
  const autoplay = ref(false)
  const lightboxItem = computed<GalleryItem | null>(() => items.value[lightboxIdx.value] ?? null)

  /* ── 标签弹窗 ── */
  const tagModal = reactive({
    open: false,
    title: '',
    batch: false,
    mode: 'set' as 'set' | 'remove',
    batchIds: [] as number[],
    current: [] as string[],
    saving: false,
    input: '',
  })
  const tagModalItem = ref<GalleryItem | null>(null)

  /* ── 随机背景 ── */
  const settingsOpen = ref(false)
  const bgCat = ref('')
  const bgOptions = ref<SelectOption[]>([])
  const bgDisabled = ref(true)
  const bgBusy = ref(false)
  const bgPaused = ref(false)
  const bgMessage = ref({ text: '', kind: '' })
  const backdropUrl = ref('')
  let bgTimer: number | null = null

  /* ── 请求治理 ── */
  const loadedIds = new Set<string | number>()
  let imageRequestId = 0
  let imageAbort: AbortController | null = null
  let albumRequestId = 0
  let albumAbort: AbortController | null = null
  let metaRequestId = 0
  let searchTimer: number | null = null

  /* ── 派生 ── */
  const currentFilters = (): api.GalleryQuery => {
    const f: api.GalleryQuery = { category: currentCat.value }
    const q = currentSearch.value.trim()
    if (q) f.q = q
    if (filters.channel) f.channel = filters.channel
    if (filters.minW) f.min_width = filters.minW
    if (filters.maxW) f.max_width = filters.maxW
    if (filters.minH) f.min_height = filters.minH
    if (filters.maxH) f.max_height = filters.maxH
    if (filters.ratio) f.ratio = filters.ratio
    if (filters.dateFrom) f.date_from = filters.dateFrom
    if (filters.dateTo) f.date_to = filters.dateTo
    if (favOnly.value) f.favorite = 1
    if (untaggedOnly.value) f.untagged = 1
    if (currentTags.value.length) f.tag = currentTags.value.join(',')
    return f
  }

  const activeFilterCount = computed(() => {
    const f = currentFilters()
    const keys = [
      'q', 'channel', 'min_width', 'max_width', 'min_height', 'max_height',
      'ratio', 'date_from', 'date_to', 'favorite', 'untagged', 'tag',
    ] as const
    return keys.filter((k) => f[k]).length
  })

  const chips = computed<FilterChip[]>(() => {
    const f = currentFilters()
    const out: FilterChip[] = []
    if (f.q) out.push({ key: 'q', label: `搜索: ${f.q}` })
    if (f.channel) out.push({ key: 'channel', label: `频道: ${f.channel}` })
    const dims: string[] = []
    if (f.min_width) dims.push(`宽≥${f.min_width}`)
    if (f.max_width) dims.push(`宽≤${f.max_width}`)
    if (f.min_height) dims.push(`高≥${f.min_height}`)
    if (f.max_height) dims.push(`高≤${f.max_height}`)
    if (dims.length) out.push({ key: 'dims', label: dims.join(' ') })
    const ratios: Record<string, string> = { landscape: '横图', portrait: '竖图', square: '方形' }
    if (f.ratio) out.push({ key: 'ratio', label: `比例: ${ratios[f.ratio] || f.ratio}` })
    const dates: string[] = []
    if (f.date_from) dates.push(`从 ${f.date_from}`)
    if (f.date_to) dates.push(`至 ${f.date_to}`)
    if (dates.length) out.push({ key: 'dates', label: dates.join(' ') })
    if (f.tag) out.push({ key: 'tag', label: `标签: ${f.tag}` })
    return out
  })

  /** 空态里的「清除筛选」按钮：与旧实现的判定条件逐项一致 */
  const canResetFilters = computed(
    () =>
      !!currentSearch.value ||
      !!filters.channel ||
      currentTags.value.length > 0 ||
      favOnly.value ||
      untaggedOnly.value ||
      !!filters.ratio ||
      !!filters.dateFrom ||
      !!filters.dateTo ||
      !!filters.minW ||
      !!filters.maxW ||
      !!filters.minH ||
      !!filters.maxH,
  )

  const selCountText = computed(() => `已选 ${selIds.value.size} 张`)

  function syncUrl(): void {
    try {
      const f = currentFilters()
      const p = new URLSearchParams()
      if (f.category) p.set('category', f.category)
      if (f.tag) p.set('tag', f.tag)
      if (f.favorite) p.set('fav', '1')
      if (f.untagged) p.set('untagged', '1')
      if (f.q) p.set('q', f.q)
      if (f.channel) p.set('channel', f.channel)
      if (f.min_width) p.set('min_w', String(f.min_width))
      if (f.max_width) p.set('max_w', String(f.max_width))
      if (f.min_height) p.set('min_h', String(f.min_height))
      if (f.max_height) p.set('max_h', String(f.max_height))
      if (f.ratio) p.set('ratio', f.ratio)
      if (f.date_from) p.set('from', f.date_from)
      if (f.date_to) p.set('to', f.date_to)
      const s = p.toString()
      history.replaceState(null, '', location.pathname + (s ? `?${s}` : ''))
    } catch {
      /* 隐私模式等场景下 replaceState 会抛错：不影响浏览 */
    }
  }

  function emptyText(): string {
    if (favOnly.value) return '暂无收藏图片，点击卡片右上角 ★ 收藏'
    if (untaggedOnly.value) return '暂无未标注图片'
    if (currentTags.value.length) return '没有符合标签的图片'
    return '没有符合条件的图片'
  }

  /* ── 列表 ── */
  async function loadImages(reset: boolean): Promise<void> {
    if (!reset && (loading.value || noMore.value)) return
    if (reset && imageAbort) imageAbort.abort()
    const requestId = ++imageRequestId
    imageAbort = new AbortController()
    loading.value = true
    if (reset) {
      items.value = []
      loadedIds.clear()
      noMore.value = false
      currentPage.value = 1
      footerHidden.value = true
      gridNotice.value = null
    }
    loadMoreDisabled.value = true
    loadMoreText.value = '加载中...'
    try {
      const f = currentFilters()
      f.page = currentPage.value
      f.page_size = PAGE_SIZE
      const d = await api.fetchGallery(f, imageAbort.signal)
      if (requestId !== imageRequestId || view.value !== 'grid') return
      totalPages.value = d.pages || 0
      const incoming = d.items || []
      const fresh: GalleryItem[] = []
      for (const it of incoming) {
        const id = it.file_id || it.id
        if (!loadedIds.has(id)) {
          loadedIds.add(id)
          fresh.push(it)
        }
      }
      if (reset && fresh.length === 0) {
        gridNotice.value = { kind: 'empty', text: emptyText() }
        noMore.value = true
      } else {
        items.value.push(...fresh)
        auth.value = 'ok'
      }
      if (currentPage.value >= totalPages.value || incoming.length === 0) {
        noMore.value = true
        footerHidden.value = true
      } else {
        loadMoreDisabled.value = false
        loadMoreText.value = '加载更多'
        footerHidden.value = false
        gridProgress.value = `第 ${currentPage.value} / ${totalPages.value} 页 · 已加载 ${items.value.length} 张`
        currentPage.value += 1
      }
    } catch (error) {
      if (requestId !== imageRequestId || isAbort(error)) return
      if (reset) gridNotice.value = { kind: 'plain', text: `加载失败: ${errorMessage(error)}` }
      loadMoreDisabled.value = false
      loadMoreText.value = '加载失败，重试'
    } finally {
      if (requestId === imageRequestId) loading.value = false
    }
  }

  function loadNext(): void {
    if (!loading.value && !noMore.value) void loadImages(false)
  }

  async function loadAlbums(): Promise<void> {
    albumAbort?.abort()
    const requestId = ++albumRequestId
    albumAbort = new AbortController()
    albumState.value = { kind: 'loading', text: '正在加载相册...' }
    try {
      const f = currentFilters()
      const d = await api.fetchGalleryGroups(
        { category: f.category, q: f.q || '', group_by: 'channel' },
        albumAbort.signal,
      )
      if (requestId !== albumRequestId || view.value !== 'album') return
      albumGroups.value = d.groups || []
      albumState.value = albumGroups.value.length
        ? { kind: 'ready', text: '' }
        : { kind: 'empty', text: '没有匹配的相册' }
    } catch (error) {
      if (requestId !== albumRequestId || isAbort(error)) return
      albumState.value = { kind: 'error', text: `加载失败: ${errorMessage(error)}` }
    }
  }

  function setView(next: 'grid' | 'album'): void {
    view.value = next
    if (next === 'album') void loadAlbums()
    else void loadImages(true)
  }

  function enterAlbum(group: GalleryGroup): void {
    if (group.group_by === 'date') {
      filters.dateFrom = group.key
      filters.dateTo = group.key
    } else {
      filters.channel = group.key
    }
    setView('grid')
  }

  /* ── 分类 / 标签 / 搜索 ── */
  function switchCategory(cat: string): void {
    currentCat.value = cat
    void updateFilterMeta()
    syncUrl()
    if (favOnly.value) void loadImages(true)
    else if (view.value === 'album') void loadAlbums()
    else void loadImages(true)
  }

  function switchTag(tag: string): void {
    const i = currentTags.value.indexOf(tag)
    if (i >= 0) currentTags.value.splice(i, 1)
    else currentTags.value.push(tag)
    syncUrl()
    if (view.value === 'album') void loadAlbums()
    else void loadImages(true)
  }

  function toggleFavOnly(): void {
    favOnly.value = !favOnly.value
    syncUrl()
    void loadImages(true)
  }

  function toggleUntaggedOnly(): void {
    untaggedOnly.value = !untaggedOnly.value
    syncUrl()
    void loadImages(true)
  }

  async function loadTagTabs(): Promise<void> {
    try {
      const d = await api.fetchTags(50)
      // 标签过滤由服务端 config.yaml gallery_tags.hide 控制，这里只取前 12 个
      tagList.value = (d.data || []).slice(0, 12)
      tagBarOpen.value = false
    } catch {
      /* 标签栏保持隐藏 */
    }
  }

  function applySearch(): void {
    if (searchTimer) {
      clearTimeout(searchTimer)
      searchTimer = null
    }
    currentSearch.value = searchInput.value.trim()
    syncUrl()
    if (view.value === 'album') void loadAlbums()
    else void loadImages(true)
  }

  function scheduleSearch(): void {
    if (searchTimer) clearTimeout(searchTimer)
    searchTimer = window.setTimeout(() => {
      searchTimer = null
      applySearch()
    }, 350)
  }

  function clearSearch(): void {
    searchInput.value = ''
    applySearch()
  }

  function applyFilters(): void {
    syncUrl()
    filterPanelOpen.value = false
    void loadImages(true)
  }

  function resetFilters(): void {
    filters.channel = ''
    filters.minW = ''
    filters.maxW = ''
    filters.minH = ''
    filters.maxH = ''
    filters.ratio = ''
    filters.dateFrom = ''
    filters.dateTo = ''
    syncUrl()
    filterPanelOpen.value = false
    void loadImages(true)
  }

  function removeChip(key: string): void {
    if (key === 'q') {
      currentSearch.value = ''
      searchInput.value = ''
    } else if (key === 'channel') {
      filters.channel = ''
    } else if (key === 'dims') {
      filters.minW = ''
      filters.maxW = ''
      filters.minH = ''
      filters.maxH = ''
    } else if (key === 'ratio') {
      filters.ratio = ''
    } else if (key === 'dates') {
      filters.dateFrom = ''
      filters.dateTo = ''
    } else if (key === 'tag') {
      currentTags.value = []
    }
    syncUrl()
    void loadImages(true)
  }

  function searchByTag(tag: string): void {
    searchInput.value = tag
    applySearch()
  }

  async function updateFilterMeta(): Promise<void> {
    const requestId = ++metaRequestId
    try {
      const d = await api.fetchGalleryMeta(currentCat.value)
      if (requestId !== metaRequestId) return
      channelOptions.value = (d.channels || []).map((c) => ({
        value: c.key,
        label: `${c.name} (${c.count})`,
      }))
      if (d.date_min) {
        dateMin.value = d.date_min
        dateMax.value = d.date_max
      }
    } catch {
      /* 元数据失败不阻断浏览 */
    }
  }

  function setBgMsg(text: string, kind = ''): void {
    bgMessage.value = { text, kind }
  }

  async function loadCategories(): Promise<void> {
    try {
      const d = await api.fetchAnalytics(14)
      const cats = d.categories || []
      categories.value = cats
      bgOptions.value = [
        { value: '', label: '全部分类' },
        ...cats.map((c) => ({
          value: c.name,
          label: `${c.name} · ${c.count.toLocaleString()}张 · ${fmtBytes(c.size_bytes)}`,
        })),
      ]
      bgDisabled.value = false
      tabsReady.value = true
      void updateFilterMeta()
      if (cats.length > 0) {
        if (!currentCat.value) switchCategory('')
        else if (view.value === 'album') void loadAlbums()
        else void loadImages(true)
      } else {
        gridNotice.value = { kind: 'empty', text: '图库中还没有分类' }
        footerHidden.value = true
      }
      setBgMsg(`${cats.length} 个分类已加载`, 'success')
      let saved = ''
      try {
        saved = sessionStorage.getItem('gallery-bg-cat') || ''
      } catch {
        saved = ''
      }
      if (saved && cats.some((c) => c.name === saved)) {
        bgCat.value = saved
        void randomBg(false)
      }
    } catch (error) {
      const message = errorMessage(error)
      setBgMsg(message, 'error')
      if (/登录|API Key/.test(message)) {
        auth.value = 'no'
        gridNotice.value = { kind: 'login', text: '需要登录' }
      } else {
        gridNotice.value = { kind: 'plain', text: `加载失败: ${message}` }
      }
      footerHidden.value = true
    }
  }

  /* ── 单张操作 ── */
  async function toggleFavorite(item: GalleryItem): Promise<void> {
    const fav = item.favorite ? 0 : 1
    try {
      await api.postFavorite(item.id, fav)
      item.favorite = fav
      if (favOnly.value && !fav) {
        items.value = items.value.filter((it) => it.id !== item.id)
      }
    } catch (error) {
      notify(`操作失败: ${errorMessage(error)}`, 'error')
    }
  }

  /* ── 批量选择 ── */
  function setSelMode(on: boolean): void {
    selMode.value = on
    if (!on) selIds.value.clear()
    document.body.classList.toggle('sel-mode', on)
    document.body.classList.remove('sel-dragging')
  }

  function toggleSel(item: GalleryItem): void {
    if (selIds.value.has(item.id)) selIds.value.delete(item.id)
    else selIds.value.add(item.id)
  }

  function addSelIds(ids: number[]): void {
    for (const id of ids) selIds.value.add(id)
  }

  async function batchFavorite(fav: 1 | 0): Promise<void> {
    if (!selIds.value.size) return
    const ids = Array.from(selIds.value)
    selFavBusy.value = true
    try {
      const results = await Promise.allSettled(ids.map((id) => api.postFavorite(id, fav)))
      const okSet = new Set(ids.filter((_, i) => results[i].status === 'fulfilled'))
      const failed = ids.length - okSet.size
      for (const it of items.value) {
        if (okSet.has(it.id)) it.favorite = fav
      }
      const verb = fav ? '收藏' : '取消收藏'
      if (failed) notify(`已${verb} ${okSet.size} 张，失败 ${failed} 张`, 'error')
      else notify(`已${verb} ${okSet.size} 张`, 'success')
      if (okSet.size) {
        if (favOnly.value && !fav) items.value = items.value.filter((it) => !okSet.has(it.id))
        setSelMode(false)
      }
    } finally {
      selFavBusy.value = false
    }
  }

  async function deleteSelected(): Promise<void> {
    if (!selIds.value.size) return
    const ids = Array.from(selIds.value)
    const tag = String(currentFilters().tag || '').trim()
    const warn = tag
      ? `将从整个图库删除（移入回收站），不仅是移出「${tag}」标签。`
      : '删除后移入回收站，7 天内可在管理端恢复。'
    const ok = await confirmDialog(`确定删除选中的 ${ids.length} 张图片？\n${warn}`, { danger: true })
    if (!ok) return
    selDeleteBusy.value = true
    try {
      const d = await api.postDelete(ids)
      if (d.data && d.data.ok && d.data.ok.length) {
        const okSet = new Set(d.data.ok.map(String))
        items.value = items.value.filter((it) => !okSet.has(String(it.id)))
        setSelMode(false)
        const failedCount = d.data.failed && d.data.failed.length ? d.data.failed.length : 0
        notify(`已删除 ${d.data.ok.length} 张${failedCount ? `，失败 ${failedCount} 张` : ''}`, 'success')
      } else {
        notify('删除失败', 'error')
      }
    } catch (error) {
      notify(`操作失败: ${errorMessage(error)}`, 'error')
    } finally {
      selDeleteBusy.value = false
    }
  }

  /* ── 灯箱 ── */
  function indexOfItem(item: GalleryItem): number {
    const byIdentity = items.value.indexOf(item)
    if (byIdentity >= 0) return byIdentity
    return items.value.findIndex((it) => it.id === item.id)
  }

  function openLightbox(idx: number): void {
    if (!items.value[idx]) return
    lightboxIdx.value = idx
    lightboxOpen.value = true
  }

  function openLightboxFor(item: GalleryItem): void {
    const idx = indexOfItem(item)
    if (idx >= 0) openLightbox(idx)
  }

  function closeLightbox(): void {
    lightboxOpen.value = false
    lightboxIdx.value = -1
  }

  function navLightbox(dir: number): void {
    const next = lightboxIdx.value + dir
    if (next >= 0 && next < items.value.length) openLightbox(next)
  }

  function toggleAutoplay(): void {
    autoplay.value = !autoplay.value
  }

  function toggleFullscreen(): void {
    if (document.fullscreenElement) {
      document.exitFullscreen().catch(() => {})
    } else {
      document.documentElement.requestFullscreen().catch(() => {})
    }
  }

  async function toggleLightboxFav(): Promise<void> {
    const item = lightboxItem.value
    if (!item) return
    const fav = item.favorite ? 0 : 1
    try {
      await api.postFavorite(item.id, fav)
      item.favorite = fav
      if (favOnly.value && !fav) {
        const idx = lightboxIdx.value
        items.value = items.value.filter((it) => it.id !== item.id)
        if (items.value.length === 0) closeLightbox()
        else openLightbox(Math.min(idx, items.value.length - 1))
      }
      notify(fav ? '已收藏' : '已取消收藏', 'success')
    } catch (error) {
      notify(`操作失败: ${errorMessage(error)}`, 'error')
    }
  }

  /* ── 标签弹窗 ── */
  function openTagModal(item: GalleryItem): void {
    tagModal.title = `编辑标签 #${item.id}`
    tagModal.input = ''
    tagModal.batch = false
    tagModal.mode = 'set'
    tagModal.saving = false
    tagModal.current = parseTags(item.tags)
    tagModalItem.value = item
    tagModal.open = true
  }

  function openSelTagModal(): void {
    if (!selIds.value.size) {
      notify('请先选择图片', 'info')
      return
    }
    tagModal.title = `批量添加标签（已选 ${selIds.value.size} 张）`
    tagModal.input = ''
    tagModal.batch = true
    tagModal.mode = 'set'
    tagModal.saving = false
    tagModal.batchIds = Array.from(selIds.value)
    tagModal.current = []
    tagModalItem.value = null
    tagModal.open = true
  }

  function openSelDelTagModal(): void {
    if (!selIds.value.size) {
      notify('请先选择图片', 'info')
      return
    }
    tagModal.title = `批量删除标签（已选 ${selIds.value.size} 张）`
    tagModal.input = ''
    tagModal.batch = true
    tagModal.mode = 'remove'
    tagModal.saving = false
    tagModal.batchIds = Array.from(selIds.value)
    tagModal.current = []
    tagModalItem.value = null
    tagModal.open = true
  }

  function closeTagModal(): void {
    tagModal.open = false
  }

  async function removeSingleTag(tag: string): Promise<void> {
    const item = tagModalItem.value
    if (!item) return
    try {
      const d = await api.postTags({ id: item.id, tags: tag, mode: 'remove' })
      item.tags = d.data.tags || ''
      tagModal.current = parseTags(item.tags)
    } catch (error) {
      notify(`删除标签失败：${errorMessage(error)}`, 'error')
    }
  }

  async function saveTags(): Promise<void> {
    const value = tagModal.input
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean)
      .join(',')
    if (!value) {
      closeTagModal()
      return
    }
    if (tagModal.batch) {
      const ids = tagModal.batchIds
      if (!ids.length) {
        closeTagModal()
        return
      }
      const mode = tagModal.mode
      tagModal.saving = true
      const results = await Promise.allSettled(
        ids.map((id) => api.postTags({ id, tags: value, mode })),
      )
      const ok = results.filter((r) => r.status === 'fulfilled').length
      const fail = results.length - ok
      tagModal.saving = false
      tagModal.batch = false
      tagModal.mode = 'set'
      if (!ok) {
        notify(`操作失败${fail ? `（${fail} 张）` : ''}`, 'error')
        return
      }
      if (fail) notify(`${mode === 'remove' ? '删除' : '添加'}标签：成功 ${ok} 张，失败 ${fail} 张`, 'error')
      else notify(mode === 'remove' ? `已为 ${ok} 张图片删除标签` : `已为 ${ok} 张图片添加标签`, 'success')
      closeTagModal()
      setSelMode(false)
      void loadImages(true)
      return
    }
    const item = tagModalItem.value
    if (!item) {
      closeTagModal()
      return
    }
    try {
      const d = await api.postTags({ id: item.id, tags: value, mode: tagModal.mode })
      item.tags = d.data.tags || ''
      closeTagModal()
    } catch (error) {
      notify(`操作失败：${errorMessage(error)}`, 'error')
    }
  }

  /* ── 随机背景 ── */
  function scheduleBg(): void {
    if (bgTimer) {
      clearTimeout(bgTimer)
      bgTimer = null
    }
    if (!bgCat.value || bgPaused.value) return
    bgTimer = window.setTimeout(() => {
      bgTimer = null
      if (document.hidden) {
        scheduleBg()
        return
      }
      void randomBg(false)
    }, 15000 + Math.random() * 15000)
  }

  async function randomBg(show: boolean): Promise<void> {
    if (!bgCat.value) {
      if (show) setBgMsg('请先选择背景分类', 'error')
      return
    }
    bgBusy.value = true
    if (show) setBgMsg('正在更换...')
    try {
      const d = await api.fetchRandomImage(bgCat.value)
      const url = mediaUrl(d.data?.url || '')
      const pre = new Image()
      await new Promise<void>((resolve, reject) => {
        pre.onload = () => resolve()
        pre.onerror = () => reject(new Error('加载失败'))
        pre.src = url
      })
      backdropUrl.value = url
      try {
        sessionStorage.setItem('gallery-bg-cat', bgCat.value)
      } catch {
        /* 隐私模式下写入失败：背景仍可用 */
      }
      if (show) setBgMsg('已更换', 'success')
    } catch (error) {
      if (show) setBgMsg(errorMessage(error), 'error')
    } finally {
      bgBusy.value = false
      scheduleBg()
    }
  }

  function toggleBgPause(): void {
    bgPaused.value = !bgPaused.value
    if (!bgPaused.value) void randomBg(false)
    else if (bgTimer) {
      clearTimeout(bgTimer)
      bgTimer = null
    }
    if (!bgPaused.value) scheduleBg()
  }

  function selectBgCat(): void {
    try {
      sessionStorage.setItem('gallery-bg-cat', bgCat.value)
    } catch {
      /* 忽略 */
    }
    void randomBg(true)
  }

  function setSettingsOpen(open: boolean): void {
    settingsOpen.value = open
  }

  /* ── 初始化：URL 直达分类 / 标签 / 收藏 / 完整筛选 ── */
  function init(): void {
    const params = new URLSearchParams(location.search)
    const urlTag = params.get('tag') || ''
    if (urlTag) currentTags.value = String(urlTag).split(',').filter(Boolean)
    const urlCat = params.get('category') || ''
    if (urlCat) currentCat.value = urlCat
    if (params.get('fav') === '1') favOnly.value = true
    if (params.get('untagged') === '1') untaggedOnly.value = true
    const q = params.get('q')
    if (q) {
      currentSearch.value = q
      searchInput.value = q
    }
    filters.channel = params.get('channel') || ''
    filters.minW = params.get('min_w') || ''
    filters.maxW = params.get('max_w') || ''
    filters.minH = params.get('min_h') || ''
    filters.maxH = params.get('max_h') || ''
    filters.ratio = params.get('ratio') || ''
    filters.dateFrom = params.get('from') || ''
    filters.dateTo = params.get('to') || ''
    void loadTagTabs()
    void loadCategories()
  }

  function dispose(): void {
    imageAbort?.abort()
    albumAbort?.abort()
    if (bgTimer) clearTimeout(bgTimer)
    if (searchTimer) clearTimeout(searchTimer)
  }

  return {
    // 状态
    categories,
    tabsReady,
    currentCat,
    favOnly,
    untaggedOnly,
    currentTags,
    searchInput,
    currentSearch,
    filters,
    channelOptions,
    dateMin,
    dateMax,
    filterPanelOpen,
    items,
    totalPages,
    currentPage,
    loading,
    noMore,
    footerHidden,
    loadMoreDisabled,
    loadMoreText,
    gridProgress,
    gridNotice,
    auth,
    tagList,
    tagBarOpen,
    view,
    albumGroups,
    albumState,
    selMode,
    selIds,
    selFavBusy,
    selDeleteBusy,
    lightboxOpen,
    lightboxIdx,
    lightboxItem,
    autoplay,
    tagModal,
    tagModalItem,
    settingsOpen,
    bgCat,
    bgOptions,
    bgDisabled,
    bgBusy,
    bgPaused,
    bgMessage,
    backdropUrl,
    // 派生
    activeFilterCount,
    chips,
    canResetFilters,
    selCountText,
    currentFilters,
    // 动作
    init,
    dispose,
    loadImages,
    loadNext,
    loadAlbums,
    loadCategories,
    loadTagTabs,
    setView,
    enterAlbum,
    switchCategory,
    switchTag,
    toggleFavOnly,
    toggleUntaggedOnly,
    applySearch,
    scheduleSearch,
    clearSearch,
    applyFilters,
    resetFilters,
    removeChip,
    searchByTag,
    updateFilterMeta,
    toggleFavorite,
    setSelMode,
    toggleSel,
    addSelIds,
    batchFavorite,
    deleteSelected,
    openLightbox,
    openLightboxFor,
    closeLightbox,
    navLightbox,
    toggleAutoplay,
    toggleFullscreen,
    toggleLightboxFav,
    openTagModal,
    openSelTagModal,
    openSelDelTagModal,
    closeTagModal,
    removeSingleTag,
    saveTags,
    randomBg,
    scheduleBg,
    toggleBgPause,
    selectBgCat,
    setSettingsOpen,
    syncUrl,
  }
}

export type GalleryStore = ReturnType<typeof createGalleryStore>

export const GALLERY_KEY: InjectionKey<GalleryStore> = Symbol('tg-gallery-store')

export function useGallery(): GalleryStore {
  const store = inject(GALLERY_KEY)
  if (!store) throw new Error('useGallery() 必须在 provide(GALLERY_KEY) 的子树里调用')
  return store
}
