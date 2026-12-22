<script setup lang="ts">
import { ref } from 'vue'
import { useGallery } from '../../gallery/store'

/** AI 标签条（对应 gallery.js 的 buildTagTabs / switchTag）。 */
const store = useGallery()

const tabsRef = ref<HTMLElement | null>(null)

function scrollBy(delta: number): void {
  tabsRef.value?.scrollBy({ left: delta, behavior: 'smooth' })
}
</script>

<template>
  <div
    class="tag-bar"
    id="tagBar"
    :hidden="!store.tagBarOpen.value || !store.tagList.value.length"
  >
    <button
      class="tab-scroll-btn"
      id="tagScrollL"
      type="button"
      title="向左滚动标签"
      aria-label="向左滚动标签"
      @click="scrollBy(-260)"
    >◀</button>
    <div class="tag-tabs" id="tagTabs" ref="tabsRef">
      <span class="tag-tabs-head">✨ AI 标签</span>
      <button
        v-for="tag in store.tagList.value"
        :key="tag.tag"
        class="tag-tab"
        :class="{ active: store.currentTags.value.includes(tag.tag) }"
        type="button"
        :data-tag="tag.tag"
        @click="store.switchTag(tag.tag)"
      >{{ tag.tag }}<span class="tag-cnt">{{ tag.count }}</span></button>
    </div>
    <button
      class="tab-scroll-btn"
      id="tagScrollR"
      type="button"
      title="向右滚动标签"
      aria-label="向右滚动标签"
      @click="scrollBy(260)"
    >▶</button>
  </div>
</template>
