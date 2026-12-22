<script setup lang="ts">
import { computed } from 'vue'
import { NAV_ITEMS, currentNav } from '../../shared/nav'

const props = defineProps<{ active: string }>()

const current = computed(() => currentNav(props.active))
</script>

<template>
  <nav class="ui-nav" aria-label="主导航">
    <a
      v-for="item in NAV_ITEMS"
      :key="item.href"
      class="ui-nav-link"
      :href="item.href"
      :aria-current="item.href === current ? 'page' : undefined"
    >{{ item.label }}</a>
  </nav>
</template>
