import { createApp } from 'vue'
// CSS 顺序即迁移前 <link> 顺序：tokens（唯一令牌源）→ ui（共享组件层）→ 页面专属。
// 第一批不做 scoped CSS / CSS Modules（方案 D6），样式全部来自这三份原样搬运的文件。
import './styles/tokens.css'
import './styles/ui.css'
import './styles/portal.css'
import './styles/retheme.css'
import PortalPage from './pages/PortalPage.vue'

// portal.css 用 `body{display:flex;flex-direction:column}` + `main.ui-portal{flex:1}`
// 把页脚压到底部；多一层 #app 包装会让 body 只剩一个 flex 子项，flex:1 就失效了。
// display:contents 让 #app 不生成盒子，页面节点原样参与 body 的 flex 布局（视觉零差异）。
// 用 CSSOM 写而不是 style 属性：产物里不出现任何内联样式，样式 CSP 面不扩大。
const root = document.getElementById('app')
if (root) root.style.display = 'contents'

createApp(PortalPage).mount(root ?? document.body)
