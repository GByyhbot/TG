<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { parseTags } from '../../gallery/format'
import { mediaUrl } from '../../gallery/media'
import { useGallery } from '../../gallery/store'
import { trapFocus } from '../../composables/useFocusTrap'
import { notify } from '../../composables/useToast'

/**
 * 灯箱（对应 gallery.js 的 openLightbox / closeLightbox / navLightbox / autoplay）。
 *
 * 必须渲染在 <main id="main-content"> 之外：打开时背景 main 会被设 inert。
 * DOM 与迁移前逐字一致（含 data-gallery-action 属性），按钮改由 Vue 直接绑定，
 * 不再需要事件委托——迁移前的委托只是为了绕开 CSP 下的内联 onclick。
 */
const store = useGallery()

const rootRef = ref<HTMLElement | null>(null)
const imgRef = ref<HTMLImageElement | null>(null)
const closeRef = ref<HTMLButtonElement | null>(null)
const loading = ref(false)
const favAnim = ref<'' | 'fav-pop-in' | 'fav-pop-out' | 'rails'>('')
const closing = ref(false)
let favTimer: number | null = null
let closeTimer: number | null = null

/** 219 星标收藏：灯箱收藏按钮同卡片口径（缩 0.74 → 旋转 -24° 弹回；取消加星芒）。 */
function onFav(): void {
  const next = item.value?.favorite ? 0 : 1
  if (favTimer !== null) window.clearTimeout(favTimer)
  favAnim.value = next ? 'fav-pop-in' : 'fav-pop-out'
  favTimer = window.setTimeout(() => {
    favAnim.value = next ? '' : 'rails'
    favTimer = window.setTimeout(() => {
      favAnim.value = ''
      favTimer = null
    }, 360)
  }, 400)
  void store.toggleLightboxFav()
}

/** 关闭灯箱：先播 250ms 淡出（skill 71/69 的退场），再真正关闭。 */
function closeWithAnim(): void {
  if (closing.value) return
  closing.value = true
  if (closeTimer !== null) window.clearTimeout(closeTimer)
  closeTimer = window.setTimeout(() => {
    closeTimer = null
    closing.value = false
    store.closeLightbox()
  }, 250)
}

const open = computed(() => store.lightboxOpen.value)
const item = computed(() => store.lightboxItem.value)
const index = computed(() => store.lightboxIdx.value)
const total = computed(() => store.items.value.length)

const title = computed(() => item.value?.filename || item.value?.file_path || '')
const src = computed(() => (open.value ? mediaUrl(item.value?.url || '') : ''))
const alt = computed(() =>
  item.value
    ? `${item.value.filename || item.value.file_path || '图片'}，${item.value.width || '?'}×${item.value.height || '?'}`
    : '',
)
const ariaLabel = computed(() => `图片查看：第 ${index.value + 1} / ${total.value} 张`)
const meta = computed(() => {
  const it = item.value
  if (!it) return ''
  return [it.channel, `${it.width || '?'}×${it.height || '?'}`, `${index.value + 1} / ${total.value}`]
    .filter(Boolean)
    .join(' · ')
})
const infoMeta = computed(() => {
  const it = item.value
  if (!it) return ''
  return [it.category, it.channel, it.created_at ? String(it.created_at).slice(0, 16) : '']
    .filter(Boolean)
    .join(' · ')
})
const tags = computed(() => parseTags(item.value?.tags))
const counter = computed(() => (open.value ? `${index.value + 1} / ${total.value}` : ''))
const openHref = computed(() => mediaUrl(item.value?.url || ''))

let release: (() => void) | null = null
let lastFocus: HTMLElement | null = null
let autoplayTimer: number | null = null
let touchStart: { x: number; y: number } | null = null

function stopAutoplay(): void {
  if (autoplayTimer) {
    clearTimeout(autoplayTimer)
    autoplayTimer = null
  }
}

function startAutoplay(): void {
  stopAutoplay()
  if (store.autoplay.value && total.value > 1) {
    autoplayTimer = window.setTimeout(() => store.navLightbox(1), 4000)
  }
}

function onImgLoad(): void {
  loading.value = false
}

function onImgError(): void {
  loading.value = false
  if (open.value) notify('大图加载失败，请稍后重试', 'error')
}

function onKeydown(event: KeyboardEvent): void {
  if (!open.value) return
  if (event.key === 'Escape') closeWithAnim()
  else if (event.key === 'ArrowLeft') store.navLightbox(-1)
  else if (event.key === 'ArrowRight') store.navLightbox(1)
  else if (event.key === 'f' || event.key === 'F') {
    event.preventDefault()
    void store.toggleLightboxFav()
  } else if (event.key === ' ') {
    event.preventDefault()
    store.toggleAutoplay()
  }
}

/* 移动端左右滑动切图：横向位移 > 50px 且 > 纵向 1.5 倍，不干扰纵向滚动 */
function onTouchStart(event: TouchEvent): void {
  if (!open.value) return
  const touch = event.changedTouches[0]
  touchStart = { x: touch.clientX, y: touch.clientY }
}

function onTouchEnd(event: TouchEvent): void {
  if (!open.value || !touchStart) return
  const touch = event.changedTouches[0]
  const dx = touch.clientX - touchStart.x
  const dy = touch.clientY - touchStart.y
  touchStart = null
  if (Math.abs(dx) > 50 && Math.abs(dx) > Math.abs(dy) * 1.5) store.navLightbox(dx < 0 ? 1 : -1)
}

watch([open, src], async ([isOpen]) => {
  if (!isOpen) {
    loading.value = false
    return
  }
  loading.value = true
  await nextTick()
  const img = imgRef.value
  if (img && img.complete && img.naturalWidth > 0) loading.value = false
})

watch([open, () => store.autoplay.value, index], ([isOpen, auto]) => {
  if (!isOpen || !auto) {
    stopAutoplay()
    return
  }
  startAutoplay()
})

watch(open, async (isOpen) => {
  if (isOpen) {
    document.body.style.overflow = 'hidden'
    lastFocus = document.activeElement as HTMLElement | null
    await nextTick()
    if (rootRef.value) release = trapFocus(rootRef.value, { restore: false })
    closeRef.value?.focus()
  } else {
    document.body.style.overflow = ''
    stopAutoplay()
    if (release) {
      release()
      release = null
    }
    if (lastFocus && document.contains(lastFocus)) {
      try {
        lastFocus.focus()
      } catch {
        /* 焦点丢失可忽略 */
      }
    }
    lastFocus = null
  }
})

onMounted(() => document.addEventListener('keydown', onKeydown))
onBeforeUnmount(() => {
  document.removeEventListener('keydown', onKeydown)
  stopAutoplay()
  if (favTimer !== null) window.clearTimeout(favTimer)
  if (closeTimer !== null) window.clearTimeout(closeTimer)
  document.body.style.overflow = ''
  if (release) release()
})
</script>

<template>
  <div
    id="lightbox"
    ref="rootRef"
    class="lightbox"
    :class="{ 'lb-loading': loading }"
    role="dialog"
    aria-modal="true"
    :aria-label="ariaLabel"
    :hidden="!open"
    @click.self="store.closeLightbox()"
    @touchstart.passive="onTouchStart"
    @touchend.passive="onTouchEnd"
  >
    <div class="lightbox-top">
      <span id="lightboxMeta" class="lightbox-meta">{{ meta }}</span>
      <a
        id="lightboxOpen"
        class="lightbox-open"
        :href="openHref || '#'"
        target="_blank"
        rel="noopener"
        :hidden="!item || !item.url"
      >新标签看原图</a>
      <button
        ref="closeRef"
        class="lightbox-close"
        data-gallery-action="close"
        type="button"
        aria-label="关闭 (Esc)"
        @click="closeWithAnim()"
      >×</button>
    </div>
    <button
      class="lightbox-nav prev"
      id="lightboxPrev"
      data-gallery-action="prev"
      type="button"
      aria-label="上一张"
      :style="{ visibility: index > 0 ? 'visible' : 'hidden' }"
      @click="store.navLightbox(-1)"
    >‹</button>
    <button
      class="lightbox-nav next"
      id="lightboxNext"
      data-gallery-action="next"
      type="button"
      aria-label="下一张"
      :style="{ visibility: index < total - 1 ? 'visible' : 'hidden' }"
      @click="store.navLightbox(1)"
    >›</button>
    <img
      id="lightboxImg"
      ref="imgRef"
      :src="src"
      :alt="alt"
      @load="onImgLoad"
      @error="onImgError"
    />
    <div class="lightbox-bottom">
      <button
        class="lightbox-play"
        id="lightboxPlay"
        data-gallery-action="autoplay"
        type="button"
        :title="store.autoplay.value ? '暂停播放' : '自动播放'"
        aria-label="自动播放"
        @click="store.toggleAutoplay()"
      >{{ store.autoplay.value ? '❚❚' : '▶' }}</button>
      <div id="lightboxInfo" class="lightbox-info" :title="title">
        <b v-if="title">{{ title }}</b>
        <span v-if="infoMeta" class="lb-meta">{{ infoMeta }}</span>
        <span v-if="tags.length" class="lb-tags">
          <span v-for="tag in tags" :key="tag" class="ui-chip lb-tag">{{ tag }}</span>
        </span>
      </div>
      <span id="lightboxCounter" class="lightbox-counter">{{ counter }}</span>
      <button
        class="lightbox-fav"
        id="lightboxFav"
        data-gallery-action="fav"
        type="button"
        :class="{ on: !!item?.favorite, unfav: favAnim === 'fav-pop-out', rails: favAnim === 'rails' }"
        :title="item?.favorite ? '取消收藏 (F)' : '收藏 (F)'"
        aria-label="收藏"
        @click="onFav"
      >{{ item?.favorite ? '★' : '☆' }}</button>
      <button
        class="lightbox-full"
        id="lightboxFull"
        data-gallery-action="fullscreen"
        type="button"
        title="全屏"
        aria-label="全屏"
        @click="store.toggleFullscreen()"
      >⛶</button>
    </div>
  </div>
</template>
