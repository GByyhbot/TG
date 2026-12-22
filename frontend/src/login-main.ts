import { createApp } from 'vue'
import './styles/tokens.css'
import './styles/ui.css'
import './styles/auth.css'
import './styles/retheme.css'
import TgLogin from './pages/TgLogin.vue'

/**
 * TG 账号登录页（/tg/login）独立入口。
 *
 * 这一页不走控制台 router（它的 /tg/login 路由保留给 SPA 内部跳转），而是像门户/
 * 图库一样单独挂载：样式只引 tokens → ui → auth 三份（与迁移前 login_html.py 的
 * <link> 顺序一致），不把 admin.css / admin 路由守卫带给未登录页。
 * 数据接口 /api/tg/login/* 仍需管理员会话（403 由页面给出「请先登录控制台」）。
 */
const root = document.getElementById('app')
if (root) root.style.display = 'contents'
createApp(TgLogin).mount(root ?? document.body)
