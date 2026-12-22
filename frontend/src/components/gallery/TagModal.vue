<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useGallery } from '../../gallery/store'
import { trapFocus } from '../../composables/useFocusTrap'

/**
 * 标签编辑弹窗（对应 gallery.js 的 buildTagModal / openTagModal / openSelTagModal）。
 *
 * 渲染在 <main> 之外：打开时背景 main 设 inert。class 用 .open 控制显隐
 * （与迁移前一致，样式在 gallery.css）。
 */
const store = useGallery()
const modal = store.tagModal

const boxRef = ref<HTMLElement | null>(null)
const inputRef = ref<HTMLInputElement | null>(null)

let release: (() => void) | null = null
let lastFocus: HTMLElement | null = null

function onKeydown(event: KeyboardEvent): void {
  if (event.key === 'Escape') store.closeTagModal()
}

watch(
  () => modal.open,
  async (open) => {
    if (open) {
      lastFocus = document.activeElement as HTMLElement | null
      await nextTick()
      if (boxRef.value) release = trapFocus(boxRef.value, { restore: false })
      setTimeout(() => {
        try {
          inputRef.value?.focus()
        } catch {
          /* 元素可能已移除 */
        }
      }, 30)
    } else {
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
  },
)

onMounted(() => document.addEventListener('keydown', onKeydown))
onBeforeUnmount(() => {
  document.removeEventListener('keydown', onKeydown)
  if (release) release()
})
</script>

<template>
  <div class="tag-modal" :class="{ open: modal.open }" @click.self="store.closeTagModal()">
    <div
      ref="boxRef"
      class="tag-modal-box"
      role="dialog"
      aria-modal="true"
      aria-labelledby="tmTitle"
    >
      <h4 class="tm-title" id="tmTitle">{{ modal.title }}</h4>
      <p class="tm-hint">逗号分隔多个标签，如：黑丝,美乳</p>
      <div
        class="tm-current"
        :style="modal.current.length ? undefined : { display: 'none' }"
      >
        <span class="tm-cur-label">当前标签：</span>
        <span v-for="tag in modal.current" :key="tag" class="tm-chip">{{ tag }}<button
          class="tm-chip-x"
          type="button"
          :title="`删除标签 ${tag}`"
          @click.stop="store.removeSingleTag(tag)"
        >×</button></span>
      </div>
      <input
        ref="inputRef"
        v-model="modal.input"
        type="text"
        placeholder="输入标签，逗号分隔"
      />
      <div class="tm-actions">
        <button class="tm-cancel" type="button" @click="store.closeTagModal()">取消</button>
        <button
          class="tm-save"
          type="button"
          :disabled="modal.saving"
          @click="store.saveTags()"
        >{{ modal.saving ? '处理中...' : '保存' }}</button>
      </div>
    </div>
  </div>
</template>
