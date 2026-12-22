import { createApp } from 'vue'
import { createPinia } from 'pinia'
import './styles/tokens.css'
import './styles/ui.css'
import './styles/admin.css'
import './styles/review.css'
import './styles/auth.css'
import './styles/retheme.css'
import AdminApp from './AdminApp.vue'
import router from './router'
import { useSessionStore } from './stores/session'

/**
 * 控制台 SPA 入口（/admin/* + /admin/login + /tg/login 三组页面）。
 *
 * CSS 顺序即迁移前的 <link> 顺序：tokens（唯一令牌源）→ ui（共享组件层）→
 * admin → review → auth。三份控制台 CSS 原样搬运自 app/static（视觉冻结），
 * 新增动效规则追加在 admin.css 末尾并只用 tokens 令牌。
 *
 * 会话启动：读 /admin/session（401 → 登录壳 / 已登录 → 应用壳）；页面壳的
 * `data-auth` 仍由服务端按认证态写入，这里再同步一次以处理登录后跳转。
 */
const pinia = createPinia()
const app = createApp(AdminApp)
app.use(pinia)
app.use(router)

// #app 不生成盒子（admin.css 的 body 光晕与双栏布局按旧壳的 DOM 顶层结构假设）
const root = document.getElementById('app')
if (root) root.style.display = 'contents'

const session = useSessionStore(pinia)
const boot = (): void => {
  // 等会话就绪后再挂载：守卫里第一次导航也会 load()，但 app.mount 会触发 router 的
  // 初始导航（先以未就绪的 authenticated=false 跑一遍守卫 → 被带去 /admin/login，
  // 即使地址原本已是 /admin/categories）。先 load 一次让守卫的第一个决策就用真实会话，
  // 已登录访问任何 /admin/* 都不会先跳到登录页。
  void session.load().finally(() => {
    app.mount(root ?? document.body)
  })
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', boot, { once: true })
} else {
  boot()
}
