<script setup lang="ts">
import { computed } from 'vue'
import { ADMIN_NAV_GROUPS, adminCurrent } from '../../shared/adminNav'

/**
 * 控制台分组侧边栏（对应 app/ui_nav.py::render_admin_sidebar）。
 *
 * 「顶栏唯一 aria-current」约定：顶栏主导航已经标了当前页，侧栏用 .is-context 弱高亮，
 * 不给 aria-current（markCurrent 默认 false）。登出是表单 POST + CSRF（保留 303 语义）。
 */
const props = withDefaults(
  defineProps<{
    active: string
    csrf?: string
    markCurrent?: boolean
  }>(),
  { csrf: '', markCurrent: false },
)

const key = computed(() => (props.active || '').split('?', 1)[0].split('#', 1)[0])

function linkClass(href: string): string {
  const current = key.value === href
  if (!current) return 'nav-link'
  return props.markCurrent ? 'nav-link active' : 'nav-link is-context'
}

function linkAria(href: string): 'page' | undefined {
  return props.markCurrent && adminCurrent(href, props.active) ? 'page' : undefined
}
</script>

<template>
  <nav class="ui-sidebar" aria-label="控制台导航">
    <div class="ui-sidebar-scroll">
      <div v-for="group in ADMIN_NAV_GROUPS" :key="group.title" class="ui-sidebar-group">
        <p class="ui-sidebar-heading">{{ group.title }}</p>
        <a
          v-for="item in group.items"
          :key="item.href"
          :class="linkClass(item.href)"
          :href="item.href"
          :aria-current="linkAria(item.href)"
        >{{ item.label }}</a>
      </div>
    </div>
    <form method="post" action="/admin/logout" class="logout-form">
      <input v-if="csrf" type="hidden" name="csrf" :value="csrf" />
      <button type="submit" class="nav-link">退出登录</button>
    </form>
  </nav>
</template>
