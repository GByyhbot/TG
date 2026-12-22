<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, provide, ref } from 'vue'
import UiTopbar from '../components/shell/UiTopbar.vue'
import UiToast from '../components/ui/UiToast.vue'
import UiConfirm from '../components/ui/UiConfirm.vue'
import AlbumGrid from '../components/gallery/AlbumGrid.vue'
import CategoryBar from '../components/gallery/CategoryBar.vue'
import FilterPanel from '../components/gallery/FilterPanel.vue'
import GalleryToolbar from '../components/gallery/GalleryToolbar.vue'
import ImageGrid from '../components/gallery/ImageGrid.vue'
import Lightbox from '../components/gallery/Lightbox.vue'
import SelBar from '../components/gallery/SelBar.vue'
import TagBar from '../components/gallery/TagBar.vue'
import TagModal from '../components/gallery/TagModal.vue'
import { createGalleryStore, GALLERY_KEY } from '../gallery/store'

/**
 * 图库页（/gallery）。DOM 结构与迁移前 app/gallery_html.py 逐字一致：
 * 灯箱在 <main> 之前、toast / 标签弹窗 / 确认框在 <main> 之后（焦点陷阱要求）。
 */
const store = createGalleryStore()
provide(GALLERY_KEY, store)

const loadMoreRef = ref<HTMLButtonElement | null>(null)
const backTopHidden = ref(true)
let observer: IntersectionObserver | null = null

const backdropStyle = computed(() => {
  const url = store.backdropUrl.value
  if (!url) return undefined
  // 与旧实现一致：把双引号转义成 %22，避免 style 属性里的 url("…") 提前闭合
  return { backgroundImage: `url("${url.split('"').join('%22')}")` }
})

function onScroll(): void {
  backTopHidden.value = window.scrollY < 800
}

function scrollToTop(): void {
  window.scrollTo({ top: 0, behavior: 'smooth' })
}

onMounted(() => {
  store.init()
  window.addEventListener('scroll', onScroll, { passive: true })
  onScroll()
  if ('IntersectionObserver' in window && loadMoreRef.value) {
    observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) store.loadNext()
        }
      },
      { rootMargin: '700px 0px' },
    )
    observer.observe(loadMoreRef.value)
  }
})

onBeforeUnmount(() => {
  window.removeEventListener('scroll', onScroll)
  observer?.disconnect()
  store.dispose()
})
</script>

<template>
  <a href="#main-content" class="skip-link">跳到主要内容</a>
  <div
    id="pageBackdrop"
    class="page-backdrop"
    :class="{ visible: !!store.backdropUrl.value }"
    :style="backdropStyle"
    aria-hidden="true"
  ></div>
  <UiTopbar active="/gallery" brand-name="TG 图库" theme-button="plain" />

  <Lightbox />

  <main class="shell" id="main-content">
    <div class="gallery-sticky">
      <header>
        <h1 class="sr-only">私人图库</h1>
        <CategoryBar />
        <GalleryToolbar />
      </header>
      <div class="gallery-sticky-secondary">
        <FilterPanel />
        <TagBar />
      </div>
    </div>
    <div class="gallery-frame">
      <AlbumGrid />
      <ImageGrid />
    </div>
    <div class="grid-footer" id="gridFooter" :hidden="store.footerHidden.value">
      <button
        id="loadMoreBtn"
        ref="loadMoreRef"
        class="load-more-btn"
        type="button"
        :disabled="store.loadMoreDisabled.value"
        @click="store.loadNext()"
      >{{ store.loadMoreText.value }}</button>
      <span id="gridProgress" class="grid-progress">{{ store.gridProgress.value }}</span>
    </div>
    <SelBar />
    <button
      id="backTop"
      class="back-top"
      type="button"
      title="返回顶部"
      aria-label="返回顶部"
      :hidden="backTopHidden"
      @click="scrollToTop"
    >↑</button>
  </main>

  <UiToast />
  <TagModal />
  <UiConfirm />
</template>
