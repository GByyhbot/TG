<script setup lang="ts">
import { computed, ref } from 'vue'
import BackdropSettings from './BackdropSettings.vue'
import { useGallery } from '../../gallery/store'

/** 头部操作区：搜索 / 筛选开关 / AI 标签开关 / 视图切换 / 认证徽标 / 背景设置。 */
const store = useGallery()

const searchRef = ref<HTMLInputElement | null>(null)

const authClass = computed(() => {
  if (store.auth.value === 'ok') return 'auth-badge auth-ok'
  if (store.auth.value === 'no') return 'auth-badge auth-no'
  return 'auth-badge auth-unknown'
})

const authText = computed(() => {
  if (store.auth.value === 'ok') return '会话已认证'
  if (store.auth.value === 'no') return '未登录 · 去登录'
  return '…'
})

function onAuthClick(): void {
  if (store.auth.value === 'no') location.href = '/admin'
}

function clearAndFocus(): void {
  store.clearSearch()
  searchRef.value?.focus()
}

function setView(view: 'grid' | 'album'): void {
  if (store.view.value !== view) store.setView(view)
}
</script>

<template>
  <div class="header-actions">
    <div class="gallery-tools">
      <search class="gallery-search" aria-label="搜索图库">
        <input
          id="gallerySearch"
          ref="searchRef"
          v-model="store.searchInput.value"
          type="search"
          placeholder="搜索文件名 / 频道"
          autocomplete="off"
          @input="store.scheduleSearch()"
          @keydown.enter.prevent="store.applySearch()"
        />
        <button id="gallerySearchButton" type="button" @click="store.applySearch()">搜索</button>
      </search>
      <button
        id="gallerySearchClear"
        class="gallery-search-clear"
        type="button"
        :hidden="!store.currentSearch.value"
        @click="clearAndFocus"
      >清除</button>
    </div>
    <button
      class="filter-toggle"
      id="filterToggle"
      type="button"
      :class="{ active: store.activeFilterCount.value > 0 }"
      :aria-expanded="store.filterPanelOpen.value ? 'true' : 'false'"
      aria-controls="filterPanel"
      @click="store.filterPanelOpen.value = !store.filterPanelOpen.value"
    >筛选 <span class="badge" id="filterBadge" :hidden="store.activeFilterCount.value === 0">{{ store.activeFilterCount.value }}</span></button>
    <button
      class="tag-toggle"
      id="tagToggle"
      type="button"
      :class="{ active: store.tagBarOpen.value }"
      :aria-expanded="store.tagBarOpen.value ? 'true' : 'false'"
      aria-controls="tagBar"
      :hidden="!store.tagList.value.length"
      @click="store.tagBarOpen.value = !store.tagBarOpen.value"
    >{{ `✨ AI 标签 (${store.tagList.value.length}) ` }}<span class="tag-caret">▾</span></button>
    <div class="view-toggle" id="viewToggle" role="group" aria-label="视图切换">
      <button
        id="viewGridBtn"
        :class="{ active: store.view.value === 'grid' }"
        type="button"
        title="网格视图"
        aria-label="网格视图"
        :aria-pressed="store.view.value === 'grid' ? 'true' : 'false'"
        @click="setView('grid')"
      >🖼</button>
      <button
        id="viewAlbumBtn"
        :class="{ active: store.view.value === 'album' }"
        type="button"
        title="相册视图"
        aria-label="相册视图"
        :aria-pressed="store.view.value === 'album' ? 'true' : 'false'"
        @click="setView('album')"
      >📁</button>
    </div>
    <span id="authBadge" :class="authClass" title="认证状态" @click="onAuthClick">{{ authText }}</span>
    <BackdropSettings />
  </div>
</template>
