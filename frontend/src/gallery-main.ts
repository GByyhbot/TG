import { createApp } from 'vue'
// CSS 顺序即迁移前 <link> 顺序：tokens（唯一令牌源）→ ui（共享组件层）→ 页面专属。
import './styles/tokens.css'
import './styles/ui.css'
import './styles/gallery.css'
import './styles/retheme.css'
import GalleryPage from './pages/GalleryPage.vue'

// Service Worker 保持原路径 /sw.js（app/webapi.py:969-985 的专用路由：no-cache +
// Service-Worker-Allowed），不进 Vite 产物、不加内容 hash（内容 hash 会让
// 浏览器把每个版本当成新 SW，activate 清理逻辑失去意义）。
if ('serviceWorker' in navigator) {
  navigator.serviceWorker.register('/sw.js').catch(() => {})
}

// 与门户同一口径：#app 不生成盒子，页面节点原样参与 body 布局。
const root = document.getElementById('app')
if (root) root.style.display = 'contents'

createApp(GalleryPage).mount(root ?? document.body)
