import { fileURLToPath, URL } from 'node:url'
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// TG 前端构建配置（方案 docs/frontend-refactor-plan.md §2.8）。
//
// ★ 两项 CSP 硬约束，改动前先读：
//   1. modulePreload.polyfill 必须为 false —— Vite 默认会往 HTML 注入一段内联
//      <script>（modulepreload polyfill），公开页 CSP 是 `script-src 'self'`，
//      内联脚本被拦 → 整页白屏。
//   2. assetsInlineLimit 必须为 0 —— 控制台 CSP 没有 img-src/font-src，回落
//      default-src 'self'，即禁止 data: 资源；小资源内联成 data URI 会被拦。
//
// 多入口（portal / gallery / admin / tg-login）：两个公开页各自一份 HTML + 一份 CSS，CSS 链与
// class 名与迁移前逐字一致（视觉冻结），页面之间仍是整页跳转（与现状一致）。
const backend = process.env.TG_DEV_BACKEND || 'http://127.0.0.1:8090'

/**
 * dev 期把未经验证的页面路由 rewrite 到入口 HTML：
 *   `/` → portal.html、`/tg/login` → tg-login.html
 * （`/gallery` 由 Vite 的 htmlFallbackMiddleware 直接命中 entry；`/admin*` 走 proxy
 *  由后端 webapi.py 的页面路由回 admin.html 壳，带 data-auth。）
 * 生产构建不需要这一步（后端页面路由自行回壳）。
 */
function devPageRouteRewrite() {
  return {
    name: 'tg-dev-page-route-rewrite',
    apply: 'serve' as const,
    configureServer(server: {
      middlewares: {
        use: (fn: (req: { url?: string }, res: unknown, next: () => void) => void) => void
      }
    }) {
      server.middlewares.use((req, _res, next) => {
        const url = req.url || '/'
        const [pathname, query] = url.split('?', 2)
        const qs = query ? `?${query}` : ''
        if (pathname === '/' || pathname === '/index.html') {
          req.url = '/portal.html' + qs
        } else if (pathname === '/tg/login' || pathname === '/tg/login/') {
          req.url = '/tg-login.html' + qs
        }
        next()
      })
    },
  }
}

export default defineConfig({
  base: '/',
  plugins: [vue(), devPageRouteRewrite()],
  build: {
    modulePreload: { polyfill: false },
    assetsInlineLimit: 0,
    cssCodeSplit: true,
    target: 'es2020',
    sourcemap: false,
    emptyOutDir: true,
    rollupOptions: {
      input: {
        portal: fileURLToPath(new URL('./portal.html', import.meta.url)),
        gallery: fileURLToPath(new URL('./gallery.html', import.meta.url)),
        admin: fileURLToPath(new URL('./admin.html', import.meta.url)),
        'tg-login': fileURLToPath(new URL('./tg-login.html', import.meta.url)),
      },
      output: {
        entryFileNames: 'assets/[name]-[hash].js',
        chunkFileNames: 'assets/[name]-[hash].js',
        assetFileNames: 'assets/[name]-[hash].[ext]',
      },
    },
  },
  server: {
    // CSP 的 connect-src 缺省回落 default-src 'self'：开发期一律走同源代理，
    // 不让浏览器直连后端（跨域 + HMR 的 ws:// 都会被拦）。
    hmr: { overlay: false },
    // 开发期把无扩展名的页面路由 rewrite 到入口 HTML（/ → portal.html、
    // /gallery → gallery.html 已由 Vite 自带 fallback 处理；/admin* 走 proxy 由后端
    // 回 admin.html 壳；/tg/login 见 pageRouteDevRewrite）。
    proxy: Object.fromEntries(
      [
        '/api',
        '/admin',
        '/images',
        '/thumbs',
        '/icon.svg',
        '/manifest.webmanifest',
        '/sw.js',
        '/ui-theme.js',
        '/assets',
      ].map((path) => [path, { target: backend, changeOrigin: false }]),
    ),
  },
})
