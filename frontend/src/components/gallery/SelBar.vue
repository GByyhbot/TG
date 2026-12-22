<script setup lang="ts">
import { useGallery } from '../../gallery/store'

/** 底部批量操作条（对应 gallery.js 的 selBar / setSelMode / batchFavorite / 删除）。 */
const store = useGallery()
</script>

<template>
  <div class="sel-bar" id="selBar">
    <button
      id="selToggle"
      class="sel-toggle-btn"
      type="button"
      title="批量管理"
      :class="{ active: store.selMode.value }"
      @click="store.setSelMode(!store.selMode.value)"
    >{{ store.selMode.value ? '完成' : '☑ 批量管理' }}</button>
    <span id="selCount" class="sel-count">{{ store.selCountText.value }}</span>
    <div class="sel-actions" id="selActions" :hidden="!store.selMode.value">
      <button
        id="selDelete"
        class="sel-delete-btn"
        type="button"
        :disabled="store.selDeleteBusy.value"
        @click="store.deleteSelected()"
      >{{ store.selDeleteBusy.value ? '删除中...' : '删除选中' }}</button>
      <button
        id="selFav"
        class="sel-tag-btn"
        type="button"
        title="收藏选中图片"
        :disabled="store.selFavBusy.value"
        @click="store.batchFavorite(1)"
      >★ 收藏</button>
      <button
        id="selUnfav"
        class="sel-tag-btn"
        type="button"
        title="取消收藏选中图片"
        :disabled="store.selFavBusy.value"
        @click="store.batchFavorite(0)"
      >☆ 取消收藏</button>
      <button id="selDelTag" class="sel-tag-btn" type="button" @click="store.openSelDelTagModal()">删除标签</button>
      <button id="selTag" class="sel-tag-btn" type="button" @click="store.openSelTagModal()">添加标签</button>
      <button id="selCancel" class="sel-cancel-btn" type="button" @click="store.setSelMode(false)">取消</button>
    </div>
  </div>
</template>
