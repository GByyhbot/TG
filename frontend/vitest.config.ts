import { fileURLToPath, URL } from 'node:url'
import { defineConfig } from 'vitest/config'
import vue from '@vitejs/plugin-vue'

// 单测口径（方案 §3.2）：stub 数据 + 组件单测，**不开真机浏览器、不碰真实数据**。
// 环境用 happy-dom（jsdom 在本仓库的镜像门禁里不可用；前端单测只在构建机/CI 跑）。
export default defineConfig({
  plugins: [vue()],
  resolve: {
    alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) },
  },
  test: {
    environment: 'happy-dom',
    include: ['tests/**/*.spec.ts'],
    globals: false,
    restoreMocks: true,
    clearMocks: true,
  },
})
