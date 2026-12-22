<script setup lang="ts">
import { computed } from 'vue'
import { offlineState } from '../../composables/useOffline'

/**
 * 断网提示（ui-motion skill 56 · Offline Banner）：
 *   顶部细横幅从屏幕边缘滑入（300ms ease-out + 轻微回弹），恢复后变绿 250ms，
 *   停留约 1s 后 300ms 收起；不压暗页面、不挡操作、不弹系统 alert。
 */
const state = offlineState
const visible = computed(() => state.value !== 'hidden')
</script>

<template>
  <div
    v-if="visible"
    class="offline-banner"
    :class="state"
    role="status"
    aria-live="polite"
  >
    <span class="offline-dot" aria-hidden="true"></span>
    <span v-if="state === 'offline'">网络已断开 · 已加载内容仍可查看，恢复后自动重连</span>
    <span v-else>网络已恢复</span>
  </div>
</template>
