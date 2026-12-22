<script setup lang="ts">
import UiNav from './UiNav.vue'

/**
 * 全站顶栏外壳（对应迁移前 index_html.py / gallery_html.py / views/shell.py 的
 * `<header class="ui-topbar">`）。
 *
 * 主题按钮由 /ui-theme.js 在 DOM 就绪后按 id 接管（#theme-toggle / #themeToggle），
 * 因此这里只渲染同一份 DOM，不绑定 click、也不写 aria-pressed——
 * 绑定会与 ui-theme.js 抢同一个属性。
 */
withDefaults(
  defineProps<{
    active: string
    brandName: string
    /** icon=带 .theme-icon 子元素（门户）；plain=纯文本按钮（图库）；admin=控制台（版本徽章 + 主题文案） */
    themeButton?: 'icon' | 'plain' | 'admin'
    /** 构建版本（仅控制台） */
    version?: string
  }>(),
  { themeButton: 'icon', version: '' },
)
</script>

<template>
  <header class="ui-topbar">
    <div class="ui-topbar-inner">
      <div class="ui-brand">
        <span class="ui-brand-mark" aria-hidden="true">
          <!-- 品牌标：三色渐变上的几何折光，比文字 TG 更有识别度；纯装饰 aria-hidden -->
          <svg viewBox="0 0 24 24" width="18" height="18" fill="none" aria-hidden="true">
            <path d="M4 8.2 9.2 19h5.6L20 8.2 16.4 6l-4.4 6.6L7.6 6 4 8.2Z" fill="currentColor" fill-opacity=".95"/>
          </svg>
        </span>
        <span class="ui-brand-name">{{ brandName }}</span>
      </div>
      <UiNav :active="active" />
      <div class="ui-topbar-tools">
        <span v-if="themeButton === 'admin'" id="admin-version-badge" class="ui-badge accent" title="构建版本">{{ version || '—' }}</span>
        <button
          v-if="themeButton === 'icon'"
          id="themeToggle"
          class="ui-btn ghost small"
          type="button"
          aria-label="切换主题"
          title="切换深浅主题"
        ><span class="theme-icon">🌙</span></button>
        <button
          v-else-if="themeButton === 'admin'"
          id="theme-toggle"
          class="theme-button"
          type="button"
          aria-label="切换深浅主题"
        ><span class="theme-icon" aria-hidden="true">🌙</span><span class="theme-label">切换主题</span></button>
        <button
          v-else
          id="themeToggle"
          class="ui-btn ghost small"
          type="button"
          title="切换主题"
          aria-label="切换主题"
        >🌙</button>
      </div>
    </div>
  </header>
</template>
