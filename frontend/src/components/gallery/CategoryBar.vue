<script setup lang="ts">
import { ref } from 'vue'
import { useGallery } from '../../gallery/store'

/** 分类条：收藏 / 未标注 / 全部 / 各分类（对应 gallery.js 的 buildTabs + updateActiveTab）。 */
const store = useGallery()

const tabsRef = ref<HTMLElement | null>(null)

function scrollBy(delta: number): void {
  tabsRef.value?.scrollBy({ left: delta, behavior: 'smooth' })
}
</script>

<template>
  <div class="category-bar" id="categoryBar">
    <button
      class="tab-scroll-btn"
      id="catScrollL"
      type="button"
      title="向左滚动分类"
      aria-label="向左滚动分类"
      :hidden="!store.tabsReady.value"
      @click="scrollBy(-260)"
    >◀</button>
    <nav
      class="category-tabs"
      id="categoryTabs"
      ref="tabsRef"
      :hidden="!store.tabsReady.value"
    >
      <button
        id="favTab"
        class="category-tab fav-tab"
        :class="{ active: store.favOnly.value }"
        type="button"
        @click="store.toggleFavOnly()"
      >★ 收藏</button>
      <button
        id="untaggedTab"
        class="category-tab"
        :class="{ active: store.untaggedOnly.value }"
        type="button"
        @click="store.toggleUntaggedOnly()"
      >未标注</button>
      <button
        class="category-tab"
        :class="{ active: store.currentCat.value === '' }"
        type="button"
        data-cat=""
        @click="store.switchCategory('')"
      >全部</button>
      <button
        v-for="cat in store.categories.value"
        :key="cat.name"
        class="category-tab"
        :class="{ active: store.currentCat.value === cat.name }"
        type="button"
        :data-cat="cat.name"
        @click="store.switchCategory(cat.name)"
      >{{ cat.name }} ({{ cat.count }})</button>
    </nav>
    <button
      class="tab-scroll-btn"
      id="catScrollR"
      type="button"
      title="向右滚动分类"
      aria-label="向右滚动分类"
      :hidden="!store.tabsReady.value"
      @click="scrollBy(260)"
    >▶</button>
  </div>
</template>
