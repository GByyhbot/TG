<script setup lang="ts">
import { computed, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import UiTopbar from '../components/shell/UiTopbar.vue'
import UiSidebar from '../components/shell/UiSidebar.vue'
import UiToast from '../components/ui/UiToast.vue'
import UiConfirm from '../components/ui/UiConfirm.vue'
import OfflineBanner from '../components/admin/OfflineBanner.vue'
import { useSessionStore } from '../stores/session'
import { initOfflineBanner } from '../composables/useOffline'

/**
 * 控制台外壳：顶栏（主导航 + 版本徽章 + 主题按钮）+ 分组侧边栏 + <main id="main-content">。
 *   弹层（确认框 / toast / 断网横幅）必须渲染在 <main> 之外：焦点陷阱会给 main 设 inert。
 *   页面切换动效（foundations 整页转场）：<RouterView> 外包一层 450ms 淡入 + 8px 上移。
 *   active 取 route.path；顶栏「当前页」由 UiNav 按最长前缀命中（/admin 全归控制台）。
 */
const route = useRoute()
const session = useSessionStore()
const active = computed(() => route.path)

// main 区域的 class 契约（迁移前 render_shell 的 main_class）
const mainClass = computed(() => {
  switch (route.name) {
    case 'admin-stats':
      return 'stats-main'
    case 'admin-export':
    case 'admin-ai':
      return 'page-main'
    case 'admin-junk':
      return 'page-main junk-page'
    default:
      return 'main'
  }
})

onMounted(() => {
  // 登录是在 SPA 内完成的（fetch POST /admin/login 后 router.replace），服务端壳的
  // data-auth 仍是打开页面那一刻的值（anonymous）。进入控制台布局时同步成 session，
  // 让 body 属性与当前页面语义一致（退出登录走整页 POST 303，壳自然回到 anonymous）。
  if (typeof document !== 'undefined') document.body.dataset.auth = 'session'
  initOfflineBanner()
  void session.load()
})
</script>

<template>
  <a href="#main-content" class="skip-link">跳到主要内容</a>
  <OfflineBanner />
  <UiTopbar active="/admin" brand-name="TG 图库" theme-button="admin" :version="session.version" />
  <div class="ui-admin-layout">
    <UiSidebar :active="active" :csrf="session.csrf" :mark-current="false" />
    <main id="main-content" :class="mainClass">
      <RouterView v-slot="{ Component }">
        <Transition name="rv-page" mode="out-in">
          <component :is="Component" :key="route.path" class="page-enter" />
        </Transition>
      </RouterView>
    </main>
  </div>
  <UiToast />
  <UiConfirm />
</template>
