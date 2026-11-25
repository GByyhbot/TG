"""页签与主导航的「当前页」语义（frontend.md M28 / M27）。

规则：`aria-current="page"` 只描述「你在这页」，相似审核/回收站两个静态页的顶栏已承担
该语义，页签里的同组链接改用 `.is-context` 弱高亮；控制台壳层（render_shell）仍按
active 精确标记，统计页保持顶栏 + 页签 2 个（test_admin.py 钉死）。

M27 之后主导航不再逐页手写：静态页源码里只有 `<!--UI_NAV-->` 占位，
所以本文件的静态页断言一律跑在「注入之后」的产物上——那才是用户拿到的 HTML。
"""

import re
import unittest
from pathlib import Path

from app.admin import render_navigation
from app.ui_nav import NAV_ITEMS, NAV_PLACEHOLDER, current_nav, inject_static_nav, render_nav

STATIC_DIR = Path(__file__).resolve().parent.parent / "app" / "static"


def _static_page(name, active):
    return inject_static_nav((STATIC_DIR / name).read_text(encoding="utf-8"), active)


def _subtabs_block(html_text):
    m = re.search(r'<nav class="ui-subtabs"[\s\S]*?</nav>', html_text)
    assert m, "找不到控制台次级页签区块"
    return m.group(0)


class StaticPageCurrentSemanticsTests(unittest.TestCase):
    def test_similar_page_marks_only_topbar_as_current(self):
        page = _static_page("similar.html", "/admin/similar")
        self.assertEqual(page.count('aria-current="page"'), 1)
        self.assertIn('href="/admin/similar" aria-current="page"', page)
        self.assertNotIn('aria-current', _subtabs_block(page))

    def test_trash_page_marks_only_topbar_as_current(self):
        page = _static_page("trash.html", "/admin/trash")
        self.assertEqual(page.count('aria-current="page"'), 1)
        self.assertIn('href="/admin" aria-current="page"', page)
        self.assertNotIn('aria-current', _subtabs_block(page))

    def test_context_links_use_weak_highlight_instead_of_active(self):
        for name, path in (("similar.html", "/admin/junk"), ("trash.html", "/admin/trash")):
            page = (STATIC_DIR / name).read_text(encoding="utf-8")
            self.assertIn(f'class="nav-link is-context" href="{path}"', _subtabs_block(page))
            self.assertNotIn(f'class="nav-link active" href="{path}"', page)

    def test_is_context_style_is_defined_once(self):
        css = (STATIC_DIR / "admin.css").read_text(encoding="utf-8")
        self.assertEqual(css.count(".nav-link.is-context"), 1)
        self.assertIn("var(--accent-soft)", css.split(".nav-link.is-context")[1].split("}")[0])


class ShellNavigationCurrentSemanticsTests(unittest.TestCase):
    def test_only_the_active_link_is_current(self):
        nav = render_navigation("/admin/stats", "csrf")
        self.assertEqual(nav.count('aria-current="page"'), 1)
        self.assertIn('class="nav-link active" href="/admin/stats" aria-current="page"', nav)

    def test_console_root_marks_only_overview(self):
        nav = render_navigation("/admin", "csrf")
        self.assertEqual(nav.count('aria-current="page"'), 1)
        self.assertIn('href="/admin" aria-current="page"', nav)


class NavSingleSourceTests(unittest.TestCase):
    """M27：主导航只有一处定义，四页顺序一致，静态页只剩占位。"""

    ORDER = [href for href, _label in NAV_ITEMS]

    def test_static_pages_keep_only_the_placeholder(self):
        for name in ("similar.html", "trash.html"):
            raw = (STATIC_DIR / name).read_text(encoding="utf-8")
            self.assertEqual(raw.count(NAV_PLACEHOLDER), 1, f"{name} 缺主导航占位")
            self.assertNotIn('class="ui-nav"', raw, f"{name} 仍手写了主导航")

    def test_all_pages_render_the_same_order(self):
        from app.admin import render_shell
        from app.gallery_html import GALLERY_HTML
        from app.index_html import INDEX_HTML

        pages = {
            "门户": INDEX_HTML,
            "图库": GALLERY_HTML,
            "相似审核": _static_page("similar.html", "/admin/similar"),
            "回收站": _static_page("trash.html", "/admin/trash"),
            "控制台": render_shell(title="t", heading="h", subtitle="s", active="/admin/stats",
                                   body="", csrf_token="c"),
        }
        for name, page in pages.items():
            block = re.search(r'<nav class="ui-nav"[\s\S]*?</nav>', page).group(0)
            self.assertEqual(re.findall(r'href="([^"]+)"', block), self.ORDER, f"{name} 主导航顺序漂移")
            self.assertEqual(block.count('aria-current="page"'), 1, f"{name} 顶栏当前页数量不对")

    def test_console_item_does_not_steal_similar(self):
        # /admin/similar 命中更长的前缀，不该同时把「控制台」也标成当前页
        self.assertEqual(current_nav("/admin/similar"), "/admin/similar")
        self.assertEqual(current_nav("/admin/stats"), "/admin")
        self.assertEqual(current_nav("/"), "/")
        self.assertEqual(current_nav("/gallery"), "/gallery")
        self.assertEqual(render_nav("").count('aria-current="page"'), 0, "登录页不该有当前页")


if __name__ == "__main__":
    unittest.main()
