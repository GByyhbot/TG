<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { fetchMedia } from '../../api/gallery'
import { cardAriaLabel, cardMetaText, parseTags } from '../../gallery/format'
import {
  MEDIA_RETRY_LIMIT,
  mediaDelay,
  mediaToken,
  setImageSource,
  sleep,
  waitForImage,
} from '../../gallery/media'
import { useGallery } from '../../gallery/store'
import type { GalleryItem } from '../../types/api'

/**
 * 单张图片卡片（对应 app/static/gallery.js 的 renderItems）。
 *
 * <img> 的 src 故意不走响应式绑定：签名地址 15 分钟过期，失败后要按退避重试并
 * 刷新签名，绑定会把「上一次 src」在重渲染时写回去，把恢复流程打断。
 * 卡片上的 class / 文本（收藏态、标签、尺寸信息）仍然是响应式的。
 */
const props = defineProps<{ item: GalleryItem; selected: boolean }>()
const emit = defineEmits<{ (e: 'layout', urgent?: boolean): void }>()

const store = useGallery()

const cardRef = ref<HTMLElement | null>(null)
const imgRef = ref<HTMLImageElement | null>(null)
const status = ref<'loading' | 'loaded' | 'error'>('loading')
const ratio = ref(
  String(props.item.width && props.item.height ? props.item.width / props.item.height : 4 / 5),
)

const tags = computed(() => parseTags(props.item.tags))
const metaText = computed(() => cardMetaText(props.item))
const ariaLabel = computed(() => cardAriaLabel(props.item))

let createdToken = 0
let recovering = false
const favAnim = ref<'' | 'fav-pop-in' | 'fav-pop-out' | 'rails'>('')
let favTimer: number | null = null

/** 219 星标收藏：点收藏 → 缩 0.74 旋转 -24° spring 弹回；取消 → 反向 + 三条星芒 0.34s。 */
function onFavClick(): void {
  const next = props.item.favorite ? 0 : 1
  if (favTimer !== null) window.clearTimeout(favTimer)
  favAnim.value = next ? 'fav-pop-in' : 'fav-pop-out'
  favTimer = window.setTimeout(() => {
    favAnim.value = next ? '' : 'rails'
    favTimer = window.setTimeout(() => {
      favAnim.value = ''
      favTimer = null
    }, 360)
  }, 400)
  void store.toggleFavorite(props.item)
}

function markFailed(): void {
  status.value = 'error'
  emit('layout')
}

/** DB 宽高缺失时用加载后的真实尺寸校正一次占位比例。 */
function correctRatio(): void {
  const img = imgRef.value
  if (!(props.item.width && props.item.height) && img && img.naturalWidth && img.naturalHeight) {
    ratio.value = String(img.naturalWidth / img.naturalHeight)
  }
  emit('layout')
}

function markLoaded(): void {
  status.value = 'loaded'
  correctRatio()
}

async function refreshMedia(): Promise<void> {
  const d = await fetchMedia(props.item.id)
  if (d.data) {
    // eslint-disable-next-line vue/no-mutating-props -- 迁移前既定实现：刷新签名后原地更新列表项（store 的 items 是响应式对象）
    props.item.url = d.data.url
    // eslint-disable-next-line vue/no-mutating-props
    props.item.thumbnail_url = d.data.thumbnail_url
  }
}

function detached(): boolean {
  return !cardRef.value || !cardRef.value.isConnected
}

async function recover(): Promise<void> {
  if (recovering) return
  recovering = true
  status.value = 'loading'
  try {
    const img = imgRef.value
    if (!img) return
    for (let attempt = 0; attempt < MEDIA_RETRY_LIMIT; attempt += 1) {
      await sleep(mediaDelay(attempt))
      if (detached()) return
      if (attempt === 1) {
        try {
          await refreshMedia()
        } catch {
          /* 刷新失败继续按旧地址试 */
        }
      }
      const token = setImageSource(img, props.item.thumbnail_url || props.item.url)
      if (await waitForImage(img, token)) return
      if (detached()) return
    }
    try {
      await refreshMedia()
    } catch {
      /* 忽略：最后再用旧地址试一次原图 */
    }
    if (detached()) return
    const token = setImageSource(img, props.item.url)
    if (await waitForImage(img, token)) return
  } catch {
    /* 恢复流程里的异常一律落到失败态 */
  } finally {
    recovering = false
  }
  markFailed()
}

function onCardClick(): void {
  if (status.value === 'error') {
    void recover()
    return
  }
  if (store.selMode.value) store.toggleSel(props.item)
  else store.openLightboxFor(props.item)
}

function onCardKeydown(event: KeyboardEvent): void {
  if (event.key === 'Enter' || event.key === ' ') {
    event.preventDefault()
    onCardClick()
  }
}

onBeforeUnmount(() => {
  if (favTimer !== null) window.clearTimeout(favTimer)
})

onMounted(() => {
  const img = imgRef.value
  if (!img) return
  img.onload = () => markLoaded()
  // 只处理「首帧失败」；恢复流程启动后的 token 变化由 waitForImage 接管。
  img.onerror = () => {
    if (mediaToken(img) !== createdToken) return
    void recover()
  }
  createdToken = setImageSource(img, props.item.thumbnail_url || props.item.url)
})
</script>

<template>
  <div
    ref="cardRef"
    class="image-card"
    :class="{
      loading: status === 'loading',
      'img-error': status === 'error',
      faved: !!item.favorite,
      sel: selected,
    }"
    :style="{ aspectRatio: ratio }"
    :data-id="String(item.id)"
    tabindex="0"
    role="button"
    :aria-label="ariaLabel"
    @click="onCardClick"
    @keydown="onCardKeydown"
  >
    <img ref="imgRef" loading="lazy" :alt="item.filename || ''" />
    <button
      class="fav-btn"
      :class="{ on: !!item.favorite, unfav: favAnim === 'fav-pop-out', rails: favAnim === 'rails' }"
      type="button"
      :title="item.favorite ? '取消收藏' : '收藏'"
      :aria-label="item.favorite ? '取消收藏' : '收藏'"
      @click.stop="onFavClick"
    >{{ item.favorite ? '★' : '☆' }}</button>
    <button
      class="tag-btn"
      type="button"
      title="编辑标签"
      aria-label="编辑标签"
      @click.stop="store.openTagModal(item)"
    >✎</button>
    <div class="m-overlay">
      <div class="card-meta">{{ metaText }}</div>
      <div class="card-tags">
        <span
          v-for="tag in tags"
          :key="tag"
          class="card-tag"
          @click.stop="store.searchByTag(tag)"
        >{{ tag }}</span>
      </div>
    </div>
  </div>
</template>
