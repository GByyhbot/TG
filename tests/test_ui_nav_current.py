# -*- coding: utf-8 -*-
"""页签与主导航的「当前页」语义（frontend.md M28 / M27，Vue 版）。

批次 2 控制台 Vue 化后，导航的单一来源与「当前页」语义落在：

- 主导航 `frontend/src/shared/nav.ts`（与 app/ui_nav.py::NAV_ITEMS 逐项一致，
  tests/test_frontend_source_guards.py::NavParityTests 钉住）+ `UiNav.vue`；
- 控制台分组侧边栏 `frontend/src/shared/adminNav.ts`（4 组 9 页）+ `UiSidebar.vue`，
  「顶栏唯一 aria-current」约定：侧栏用 `.is-context` 弱高亮，不给 aria-current
  （markCurrent=false）；
- 控制台壳层 `AdminLayout.vue` 用 `adminCurrent()` 判定顶栏当前页。

旧的 `render_navigation` / `render_shell` / `<!--UI_NAV-->` 占位注入已随服务端模板下线。
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "frontend" / "src"
NAV_TS = (SRC / "shared" / "nav.ts").read_text(encoding="utf-8")
ADMIN_NAV_TS = (SRC / "shared" / "adminNav.ts").read_text(encoding="utf-8")
UI_NAV = (SRC / "components" / "shell" / "UiNav.vue").read_text(encoding="utf-8")
UI_SIDEBAR = (SRC / "components" / "shell" / "UiSidebar.vue").read_text(encoding="utf-8")
ADMIN_LAYOUT = (SRC / "layouts" / "AdminLayout.vue").read_text(encoding="utf-8")
ADMIN_CSS = (SRC / "styles" / "admin.css").read_text(encoding="utf-8")


class StaticPageCurrentSemanticsTests(unittest.TestCase):
    """「顶栏唯一 aria-current」：侧栏当前页用 .is-context 弱高亮。"""

    def test_is_context_style_is_defined_once(self):
        self.assertEqual(ADMIN_CSS.count(".nav-link.is-context"), 1)
        self.assertIn("var(--accent-soft)", ADMIN_CSS.split(".nav-link.is-context")[1].split("}")[0])

    def test_sidebar_uses_is_context_when_mark_current_is_false(self):
        self.assertIn("'nav-link is-context'", UI_SIDEBAR)
        self.assertIn("markCurrent: false", UI_SIDEBAR)
        self.assertIn("linkAria", UI_SIDEBAR)
        self.assertIn("props.markCurrent && adminCurrent(href, props.active) ? 'page' : undefined", UI_SIDEBAR)

    def test_layout_does_not_mark_sidebar_current(self):
        self.assertIn(':mark-current="false"', ADMIN_LAYOUT,
                      "控制台壳层不得让侧栏再标 aria-current（顶栏唯一）")


class ShellNavigationCurrentSemanticsTests(unittest.TestCase):
    def test_topbar_nav_marks_only_the_active_link(self):
        self.assertIn("import { NAV_ITEMS, currentNav } from '../../shared/nav'", UI_NAV)
        self.assertIn("v-for=\"item in NAV_ITEMS\"", UI_NAV)
        self.assertIn(":aria-current=\"item.href === current ? 'page' : undefined\"", UI_NAV)

    def test_admin_current_owns_every_admin_page(self):
        from app.ui_nav import current_nav

        self.assertEqual(current_nav("/admin/similar"), "/admin")
        self.assertEqual(current_nav("/admin/stats"), "/admin")
        self.assertEqual(current_nav("/"), "/")

    def test_all_pages_render_the_same_order(self):
        from app.ui_nav import NAV_ITEMS

        order = [href for href, _label in NAV_ITEMS]
        found = re.findall(r"href:\s*'([^']+)'", NAV_TS)
        self.assertEqual(order, found, "nav.ts 的主导航顺序漂移")
        labels = re.findall(r"label:\s*'([^']+)'", NAV_TS)
        self.assertEqual([label for _, label in NAV_ITEMS], labels)
        self.assertIn("href === '/' ? key === href : key.startsWith(href)", NAV_TS)


class NavSingleSourceTests(unittest.TestCase):
    """M27：主导航与侧栏都是单一来源，页面不手写第二份。"""

    def test_sidebar_groups_are_the_single_source(self):
        from app.ui_nav import ADMIN_NAV_GROUPS

        pages = [href for _, items in ADMIN_NAV_GROUPS for href, _label in items]
        self.assertEqual(len(pages), 9)
        self.assertEqual(len(set(pages)), 9)
        self.assertNotIn("/gallery", pages)
        self.assertNotIn("/", pages)
        self.assertIn("/admin/similar", pages)
        self.assertIn("/admin/trash", pages)
        # 前端侧栏同源：9 个 href 一个不少
        for href in pages:
            self.assertIn(f"'{href}'", ADMIN_NAV_TS, f"前端侧栏缺 {href}")

    def test_sidebar_carries_csrf_logout_form(self):
        self.assertIn('action="/admin/logout"', UI_SIDEBAR)
        self.assertIn('name="csrf"', UI_SIDEBAR)

    def test_public_pages_render_the_same_nav_from_the_shared_source(self):
        self.assertIn("import { NAV_ITEMS, currentNav } from '../../shared/nav'", UI_NAV)
        self.assertIn('v-for="item in NAV_ITEMS"', UI_NAV)
        self.assertIn(':aria-current="item.href === current ? \'page\' : undefined"', UI_NAV)

    def test_console_item_owns_every_admin_page(self):
        from app.ui_nav import current_nav

        self.assertEqual(current_nav("/admin/similar"), "/admin")
        self.assertEqual(current_nav("/admin/stats"), "/admin")
        self.assertEqual(current_nav("/"), "/")


if __name__ == "__main__":
    unittest.main()
