# -*- coding: utf-8 -*-
"""UI 重构护栏（2026-11-21）：令牌/组件接入、统一外壳标记、图库关键钩子。

属性：结构护栏（非浏览器行为测试）；断言源码/模板契约，不证明交互或布局实际可用。

约定（docs/ui-refactor/INVENTORY.md + 机主裁决 D1/D2）：
- 带导航四页（门户/图库/控制台/相似审核）必须含 .ui-topbar 与 .ui-nav-link；
- 登录两页为简化外壳（无导航），以 .ui-auth-shell 为约定标记；
- 全部页面引用 tokens.css 与 ui.css；
- 图库 lightbox 函数名与加载更多入口为硬契约。
"""
import unittest
from pathlib import Path

from app.gallery_html import GALLERY_HTML
# Phase 2 资产外移：图库 JS/CSS 契约改读静态文件
GALLERY_JS = (Path(__file__).resolve().parents[1] / 'app' / 'static' / 'gallery.js').read_text(encoding='utf-8')
from app.index_html import INDEX_HTML
from app.login_html import LOGIN_HTML as TG_LOGIN_HTML
from app import admin_web
from app.ui_nav import inject_static_nav

# M27：静态页的主导航是 `<!--UI_NAV-->` 占位，断言跑在注入后的产物上
SIMILAR_HTML = inject_static_nav(
    (Path(__file__).resolve().parents[1] / 'app' / 'static' / 'similar.html').read_text(encoding='utf-8'),
    '/admin/similar',
)


class UiTokenWiringTests(unittest.TestCase):
    """① 五页均引用 tokens.css 与 ui.css。"""

    def test_all_pages_link_tokens_and_ui_css(self):
        pages = {
            '门户': INDEX_HTML,
            '图库': GALLERY_HTML,
            'TG 登录': TG_LOGIN_HTML,
            '控制台登录': admin_web.LOGIN_HTML,
            '相似审核': SIMILAR_HTML,
        }
        for name, page in pages.items():
            self.assertIn('/tokens.css?', page, f'{name} 缺 tokens.css')
            self.assertIn('/ui.css?', page, f'{name} 缺 ui.css')

    def test_console_shell_links_tokens_and_ui_css(self):
        from app.admin import render_page
        page = render_page('token', status={'healthy': True})
        self.assertIn('/tokens.css?', page)
        self.assertIn('/ui.css?', page)


class UiShellMarkerTests(unittest.TestCase):
    """② 统一外壳标记：带导航四页 ui-topbar/ui-nav-link；登录两页简化外壳 ui-auth-shell。"""

    def setUp(self):
        from app.admin import render_page
        self.console = render_page('token', status={'healthy': True})

    def test_nav_pages_have_unified_topbar(self):
        for name, page in (('门户', INDEX_HTML), ('图库', GALLERY_HTML), ('相似审核', SIMILAR_HTML)):
            self.assertIn('ui-topbar', page, f'{name} 缺统一顶栏')
            self.assertIn('ui-nav-link', page, f'{name} 缺主导航链接')
        self.assertIn('ui-topbar', self.console)
        self.assertIn('ui-nav-link', self.console)

    def test_login_pages_use_simplified_shell_marker(self):
        self.assertIn('ui-auth-shell', TG_LOGIN_HTML)
        self.assertIn('ui-auth-shell', admin_web.LOGIN_HTML)


class GalleryHookGuardTests(unittest.TestCase):
    """③ 图库关键钩子：lightbox 函数名与加载更多入口。"""

    def test_lightbox_functions_are_exported(self):
        for hook in ('window.openLightbox=', 'window.closeLightbox=', 'window.navLightbox=',
                     'window.toggleAutoplay=', 'window.toggleFullscreen=', 'window.toggleLightboxFav='):
            self.assertIn(hook, GALLERY_JS)
        # Phase 2：inline onclick 改为统一事件委托；window 导出保留以维持外部兼容
        self.assertIn('data-gallery-action="close"', GALLERY_HTML)
        self.assertNotIn('onclick="closeLightbox()"', GALLERY_HTML + GALLERY_JS)
        self.assertIn("a==='close')closeLightbox()", GALLERY_JS)

    def test_load_more_entry_is_intact(self):
        self.assertEqual(GALLERY_HTML.count('id="loadMoreBtn"'), 1)
        self.assertIn("loadMoreBtn.addEventListener('click'", GALLERY_JS)
        self.assertIn("IntersectionObserver", GALLERY_JS)


if __name__ == '__main__':
    unittest.main()
