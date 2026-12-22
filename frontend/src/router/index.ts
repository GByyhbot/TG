import { createRouter, createWebHistory } from 'vue-router'
import { useSessionStore } from '../stores/session'

/**
 * 全站路由表（13 条页面路由，URL 与迁移前逐字一致）。
 *   /、/gallery、/tg/login 是公开页（Vite 产物直出，不经本 router ——
 *   见 src/portal-main.ts / gallery-main.ts）；本 router 只接管 /admin* 与 /tg/login 的等价路径。
 *
 * 页面 meta：
 *   auth: true → 需要管理会话（未登录 401 → /admin/login?expired=1&next=…）
 *   auth: false → 公开页（登录页）
 */
export const routes = [
  { path: '/', redirect: '/admin' },
  { path: '/gallery', redirect: '/' },
  { path: '/tg/login', name: 'tg-login', component: () => import('../pages/TgLogin.vue'), meta: { auth: false } },
  { path: '/admin/login', name: 'admin-login', component: () => import('../pages/AdminLogin.vue'), meta: { auth: false } },
  {
    path: '/admin',
    component: () => import('../layouts/AdminLayout.vue'),
    meta: { auth: true },
    children: [
      { path: '', name: 'admin-dashboard', component: () => import('../pages/admin/DashboardPage.vue'), meta: { auth: true, title: '运行概览 · TG 图库控制台' } },
      { path: 'stats', name: 'admin-stats', component: () => import('../pages/admin/StatsPage.vue'), meta: { auth: true, title: '图库统计 · TG 图库控制台' } },
      { path: 'categories', name: 'admin-categories', component: () => import('../pages/admin/CategoriesPage.vue'), meta: { auth: true, title: '分类配置 · TG 图库控制台' } },
      { path: 'ai-classify', name: 'admin-ai', component: () => import('../pages/admin/AiClassifyPage.vue'), meta: { auth: true, title: 'AI 分类 · TG 图库控制台' } },
      { path: 'junk', name: 'admin-junk', component: () => import('../pages/admin/JunkPage.vue'), meta: { auth: true, title: '图库检测 · TG 图库控制台' } },
      { path: 'similar', name: 'admin-similar', component: () => import('../pages/admin/SimilarPage.vue'), meta: { auth: true, title: '相似图审核与回收站 · TG 图库控制台' } },
      { path: 'trash', name: 'admin-trash', component: () => import('../pages/admin/TrashPage.vue'), meta: { auth: true, title: '回收站 · TG 图库控制台' } },
      { path: 'api', name: 'admin-api', component: () => import('../pages/admin/ApiPage.vue'), meta: { auth: true, title: 'API 管理 · TG 图库控制台' } },
      { path: 'export', name: 'admin-export', component: () => import('../pages/admin/ExportPage.vue'), meta: { auth: true, title: '数据导出 · TG 图库控制台' } },
    ],
  },
  { path: '/:pathMatch(.*)*', name: 'not-found', component: () => import('../pages/NotFound.vue'), meta: { auth: false } },
]

const router = createRouter({
  history: createWebHistory(),
  routes,
  scrollBehavior(to, _from, savedPosition) {
    if (savedPosition) return savedPosition
    if (to.hash) {
      const el = document.querySelector(to.hash)
      if (el) {
        const top = el.getBoundingClientRect().top + window.scrollY - 72
        return { top: Math.max(0, top), behavior: 'smooth' }
      }
    }
    return { top: 0 }
  },
})

router.beforeEach(async (to) => {
  const needsAuth = to.matched.some((r) => r.meta?.auth === true)
  if (!needsAuth) return true
  const session = useSessionStore()
  if (!session.ready) await session.load()
  if (session.authenticated) return true
  // 未登录：登录页自身直接放行（否则守卫会把 /admin/login?expired=1&next=… 再包一层，地址越滚越长）；
  // 其它受保护页带 next 回跳，next 只保留原始路径，防止已嵌套的脏值继续放大。
  if (to.path === '/admin/login') return true
  const rawNext = typeof to.query.next === 'string' ? to.query.next : ''
  const next = rawNext && rawNext.startsWith('/admin') && !rawNext.startsWith('/admin/login') ? rawNext : to.fullPath
  return { path: '/admin/login', query: { expired: '1', next } }
})

router.afterEach((to) => {
  const title = (to.meta?.title as string) || 'TG 图库控制台'
  if (typeof document !== 'undefined') document.title = title
})

export default router
