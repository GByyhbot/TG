# -*- coding: utf-8 -*-
"""UI 重构护栏（2026-11-21）：令牌/组件接入、统一外壳标记、图库关键钩子。

属性：结构护栏（非浏览器行为测试）；断言源码/模板契约，不证明交互或布局实际可用。

约定（docs/ui-refactor/INVENTORY.md + 机主裁决 D1/D2）：
- 带导航四页（门户/图库/控制台/相似审核）必须含 .ui-topbar 与 .ui-nav-link；
- 登录两页为简化外壳（无导航），以 .ui-auth-shell 为约定标记；
- 全部页面引用 tokens.css 与 ui.css；
- 图库 lightbox 函数名与加载更多入口为硬契约。

门户 / 图库 Vue 化（批次 1）后，这两页的令牌由 Vite 入口 import（顺序契约在
tests/test_frontend_source_guards.py），外壳标记与钩子改在组件源码上钉。
"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRONTEND_SRC = ROOT / 'frontend' / 'src'
PORTAL_PAGE = (FRONTEND_SRC / 'pages' / 'PortalPage.vue').read_text(encoding='utf-8')
GALLERY_PAGE = (FRONTEND_SRC / 'pages' / 'GalleryPage.vue').read_text(encoding='utf-8')
UI_TOPBAR = (FRONTEND_SRC / 'components' / 'shell' / 'UiTopbar.vue').read_text(encoding='utf-8')
UI_NAV = (FRONTEND_SRC / 'components' / 'shell' / 'UiNav.vue').read_text(encoding='utf-8')
LIGHTBOX = (FRONTEND_SRC / 'components' / 'gallery' / 'Lightbox.vue').read_text(encoding='utf-8')
STORE = (FRONTEND_SRC / 'gallery' / 'store.ts').read_text(encoding='utf-8')
ADMIN_LAYOUT = (FRONTEND_SRC / 'layouts' / 'AdminLayout.vue').read_text(encoding='utf-8')
ADMIN_LOGIN = (FRONTEND_SRC / 'pages' / 'AdminLogin.vue').read_text(encoding='utf-8')
TG_LOGIN = (FRONTEND_SRC / 'pages' / 'TgLogin.vue').read_text(encoding='utf-8')
ADMIN_MAIN = (FRONTEND_SRC / 'admin-main.ts').read_text(encoding='utf-8')
LOGIN_MAIN = (FRONTEND_SRC / 'login-main.ts').read_text(encoding='utf-8')


class UiTokenWiringTests(unittest.TestCase):
    """① 服务端渲染的页面均引用 tokens.css 与 ui.css。"""

    def test_all_pages_get_tokens_and_ui_css_through_vite_entries(self):
        """全部页面（含控制台与登录页）的样式由 Vite 入口 import：
        tokens.css（唯一令牌源）→ ui.css（共享组件层），顺序契约见前端源码守卫。"""
        entries = {
            '门户': ('portal-main.ts', './styles/portal.css'),
            '图库': ('gallery-main.ts', './styles/gallery.css'),
            '控制台': ('admin-main.ts', './styles/admin.css'),
            'TG 登录': ('login-main.ts', './styles/auth.css'),
        }
        for name, (entry, page_css) in entries.items():
            text = (FRONTEND_SRC / entry).read_text(encoding='utf-8')
            self.assertIn("./styles/tokens.css", text, f'{name} 入口缺 tokens.css')
            self.assertIn("./styles/ui.css", text, f'{name} 入口缺 ui.css')
            self.assertIn(page_css, text, f'{name} 入口缺页面样式')
            self.assertLess(text.index("./styles/tokens.css"), text.index("./styles/ui.css"))

    def test_console_entry_includes_console_css_bundle(self):
        for css in ('admin.css', 'review.css', 'auth.css'):
            self.assertIn(f'./styles/{css}', ADMIN_MAIN)


class UiShellMarkerTests(unittest.TestCase):
    """② 统一外壳标记：带导航四页 ui-topbar/ui-nav-link；登录两页简化外壳 ui-auth-shell。"""

    def test_nav_pages_have_unified_topbar(self):
        self.assertIn('class="ui-topbar"', UI_TOPBAR)
        self.assertIn('class="ui-nav-link"', UI_NAV)
        for name, page in (('门户', PORTAL_PAGE), ('图库', GALLERY_PAGE)):
            self.assertIn('<UiTopbar', page, f'{name} 缺统一顶栏')
            self.assertIn('import UiTopbar', page, f'{name} 没有引入顶栏组件')
        # 控制台壳（AdminLayout）同样使用 UiTopbar（admin 模式：版本徽章 + 主题按钮）
        self.assertIn('<UiTopbar', ADMIN_LAYOUT)
        self.assertIn('theme-button="admin"', ADMIN_LAYOUT)
        self.assertIn('class="ui-admin-layout"', ADMIN_LAYOUT)

    def test_login_pages_use_simplified_shell_marker(self):
        for name, page in (('TG 登录', TG_LOGIN), ('控制台登录', ADMIN_LOGIN)):
            self.assertIn('ui-auth-shell', page, f'{name} 缺简化外壳标记')


class GalleryHookGuardTests(unittest.TestCase):
    """③ 图库关键钩子：lightbox 动作与加载更多入口。"""

    def test_lightbox_functions_are_exported(self):
        for hook in ('openLightbox,', 'closeLightbox,', 'navLightbox,',
                     'toggleAutoplay,', 'toggleFullscreen,', 'toggleLightboxFav,'):
            self.assertIn(hook, STORE, f'图库状态没有导出 {hook.strip(",")}')
        # 迁移前靠 data-gallery-action 事件委托（绕开 CSP 下的内联 onclick）；
        # Vue 直接绑定，属性保留以便外部脚本与样式仍能命中。
        self.assertIn('data-gallery-action="close"', LIGHTBOX)
        self.assertNotIn('onclick=', LIGHTBOX)
        self.assertNotIn('onclick=', GALLERY_PAGE)

    def test_load_more_entry_is_intact(self):
        self.assertEqual(GALLERY_PAGE.count('id="loadMoreBtn"'), 1)
        self.assertIn('@click="store.loadNext()"', GALLERY_PAGE)
        self.assertIn('IntersectionObserver', GALLERY_PAGE)


if __name__ == '__main__':
    unittest.main()
