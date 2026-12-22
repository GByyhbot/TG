<script setup lang="ts">
import { reactive, watch } from 'vue'
import { mediaUrl } from '../../gallery/media'
import { useGallery } from '../../gallery/store'

/** 相册（按来源频道分组）视图；对应 gallery.js 的 renderAlbums / enterAlbum。 */
const store = useGallery()

// 封面加载失败时整块换成「无封面」（与旧实现 cover.innerHTML 替换一致，连角标一起没）
const coverFailed = reactive<Record<string, boolean>>({})

watch(
  () => store.albumGroups.value,
  () => {
    for (const key of Object.keys(coverFailed)) delete coverFailed[key]
  },
)
</script>

<template>
  <div id="albumGrid" class="album-grid" :hidden="store.view.value !== 'album'">
    <template v-if="store.albumState.value.kind === 'ready'">
      <div
        v-for="group in store.albumGroups.value"
        :key="group.key"
        class="album-card"
        @click="store.enterAlbum(group)"
      >
        <div class="album-cover">
          <template v-if="!coverFailed[group.key]">
            <img
              loading="lazy"
              :src="mediaUrl(group.cover)"
              :alt="group.name"
              @error="coverFailed[group.key] = true"
            />
            <span class="count-badge">{{ group.count }} 张</span>
          </template>
          <div v-else class="no-cover">无封面</div>
        </div>
        <div class="album-info">
          <strong>{{ group.name }}</strong>
          <small>{{ group.group_by === 'date' ? '按日期' : '来源频道' }}</small>
        </div>
      </div>
    </template>
    <p v-else-if="store.albumState.value.kind === 'empty'" class="grid-empty">
      {{ store.albumState.value.text }}
    </p>
    <template v-else>{{ store.albumState.value.text }}</template>
  </div>
</template>
