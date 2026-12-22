<script setup lang="ts">
/**
 * 404 兜底视图：未匹配的前端路由。不改变服务端 404 语义（未注册路径仍由 FastAPI 返回 404）。
 */
</script>

<template>
  <main class="not-found ui-auth-shell">
    <section class="ui-card">
      <h1>404</h1>
      <p>页面不存在或已被移动。</p>
      <a class="ui-btn primary" href="/admin">返回控制台</a>
    </section>
  </main>
</template>
