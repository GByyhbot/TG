<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import ImageCard from './ImageCard.vue'
import { createMasonryScheduler } from '../../gallery/masonry'
import { useGallery } from '../../gallery/store'

/**
 * 瀑布流网格 + 空态/错误态/未登录态 + 鼠标拖拽框选。
 * DOM 契约与迁移前一致：#imageGrid.image-grid 的直接子元素就是 .image-card。
 */
const store = useGallery()

const gridRef = ref<HTMLElement | null>(null)
const scheduler = createMasonryScheduler(() =>
  store.view.value === 'grid' ? gridRef.value : null,
)

/* ── 拖拽框选（长按 250ms 起框；与旧实现逐条一致） ── */
const IGNORED = 'a,button,input,textarea,.fav-btn,.tag-btn,.card-tags,.sel-bar,.category-tab,.tag-tab'
let dragStart: { x: number; y: number } | null = null
let dragTimer: number | null = null
let dragging = false
let dragBox: HTMLElement | null = null
let justDragged = false
let pointerId = -1

function moveBox(x: number, y: number): void {
  if (!dragBox || !dragStart) return
  const left = Math.min(dragStart.x, x)
  const top = Math.min(dragStart.y, y)
  dragBox.style.left = `${left}px`
  dragBox.style.top = `${top}px`
  dragBox.style.width = `${Math.abs(x - dragStart.x)}px`
  dragBox.style.height = `${Math.abs(y - dragStart.y)}px`
}

function onPointerDown(event: PointerEvent): void {
  if (event.pointerType !== 'mouse' || event.button !== 0) return
  const target = event.target as HTMLElement | null
  if (target && target.closest && target.closest(IGNORED)) return
  dragStart = { x: event.clientX, y: event.clientY }
  pointerId = event.pointerId
  dragTimer = window.setTimeout(() => {
    dragTimer = null
    dragging = true
    justDragged = true
    try {
      gridRef.value?.setPointerCapture(pointerId)
    } catch {
      /* 指针已释放：框选退化为不捕获 */
    }
    if (!store.selMode.value) store.setSelMode(true)
    document.body.classList.add('sel-dragging')
    if (!dragBox) {
      dragBox = document.createElement('div')
      dragBox.className = 'sel-drag-box'
      document.body.appendChild(dragBox)
    }
    moveBox(event.clientX, event.clientY)
  }, 250)
}

function onPointerMove(event: PointerEvent): void {
  if (dragging) moveBox(event.clientX, event.clientY)
}

function onPointerUp(event: PointerEvent): void {
  if (dragTimer) {
    clearTimeout(dragTimer)
    dragTimer = null
  }
  if (dragging && dragStart) {
    const start = dragStart
    const left = Math.min(start.x, event.clientX)
    const top = Math.min(start.y, event.clientY)
    const right = Math.max(start.x, event.clientX)
    const bottom = Math.max(start.y, event.clientY)
    dragBox?.remove()
    dragBox = null
    const picked: number[] = []
    gridRef.value?.querySelectorAll<HTMLElement>('.image-card').forEach((card) => {
      const rect = card.getBoundingClientRect()
      if (rect.right > left && rect.left < right && rect.bottom > top && rect.top < bottom) {
        const id = Number(card.dataset.id)
        if (Number.isFinite(id)) picked.push(id)
      }
    })
    store.addSelIds(picked)
    dragging = false
    dragStart = null
    document.body.classList.remove('sel-dragging')
    setTimeout(() => {
      justDragged = false
    }, 0)
  } else {
    dragStart = null
  }
}

/** 框选结束时吃掉紧随其后的 click，避免松手把最后一张卡片又点开。 */
function onCaptureClick(event: Event): void {
  if (!justDragged) return
  event.stopPropagation()
  event.preventDefault()
  justDragged = false
}

function onResize(): void {
  scheduler.queue()
}

function onCardLayout(urgent?: boolean): void {
  scheduler.queue(urgent)
}

watch(
  () => store.items.value.length,
  async () => {
    await nextTick()
    scheduler.queue(true)
  },
)

watch(
  () => store.view.value,
  async () => {
    await nextTick()
    scheduler.queue(true)
  },
)

onMounted(() => {
  window.addEventListener('resize', onResize)
  document.addEventListener('click', onCaptureClick, true)
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', onResize)
  document.removeEventListener('click', onCaptureClick, true)
  scheduler.dispose()
  if (dragTimer) clearTimeout(dragTimer)
  dragBox?.remove()
})
</script>

<template>
  <div
    id="imageGrid"
    ref="gridRef"
    class="image-grid"
    :hidden="store.view.value === 'album'"
    @pointerdown="onPointerDown"
    @pointermove="onPointerMove"
    @pointerup="onPointerUp"
    @pointercancel="onPointerUp"
  >
    <template v-if="store.items.value.length">
      <ImageCard
        v-for="item in store.items.value"
        :key="item.file_id || item.id"
        :item="item"
        :selected="store.selIds.value.has(item.id)"
        @layout="onCardLayout"
      />
    </template>
    <template v-else-if="store.gridNotice.value">
      <p v-if="store.gridNotice.value.kind === 'plain'" class="grid-empty">
        {{ store.gridNotice.value.text }}
      </p>
      <p v-else-if="store.gridNotice.value.kind === 'login'" class="grid-empty">
        需要登录：<a href="/admin">前往管理控制台登录</a> 后即可浏览图库
      </p>
      <div v-else class="grid-empty ui-empty">
        <div class="ui-empty-icon">🖼️</div>
        <p>{{ store.gridNotice.value.text }}</p>
        <button
          v-if="store.canResetFilters.value"
          type="button"
          class="ui-btn ghost small"
          @click="store.resetFilters()"
        >清除筛选</button>
      </div>
    </template>
  </div>
</template>
