<script setup lang="ts">
import { useToasts } from '../../composables/useToast'

const { toasts } = useToasts()
</script>

<template>
  <!-- 必须在 <main> 之外：弹层打开时 main 会被设 inert（焦点陷阱） -->
  <div id="toastBox" class="ui-toast-box" aria-live="polite">
    <div
      v-for="toast in toasts"
      :key="toast.id"
      class="ui-toast"
      :class="[toast.kind, { out: toast.out }]"
    >{{ toast.message }}</div>
  </div>
</template>
