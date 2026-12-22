<script setup lang="ts">
/**
 * 控制台 App 根：只放 <RouterView>（布局与页面由路由决定）。
 * 兜底：登录页 / tg 登录页自带完整壳（顶栏或品牌面板），不套 AdminLayout。
 */
</script>

<template>
  <RouterView />
</template>
