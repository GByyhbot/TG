# -*- coding: utf-8 -*-
"""控制台脚本作用域与模板来源守卫（迁移版，原 M11/M12 护栏）。

旧版钉的是 `app/static/admin.js` 的 IIFE 与 `page_script()` 外移脚本。批次 2 控制台
Vue 化后，这两条被 TypeScript 模块 + Vue SFC 天然满足（编译单元，无全局泄漏），
本文件改为钉住同一组风险在 Vue 工程里的等价物：

1. **无全局泄漏**：源码里不得出现 `window.X =` 形式的赋值（主题脚本由 /ui-theme.js 单独负责）；
2. **无内联脚本/内联事件**：控制台 HTML 的脚本只能来自 Vite 入口与 ui-theme.js；
3. **分类行单一来源**：分类行模板只有 `CategoriesPage.vue` 一处（旧 Python 行模板 +
   JS 字符串双源已随视图层删除）；
4. **旧页脚本已下线**：admin.js / admin-tabs.js / admin-stats.js / admin-junk.js /
   admin-ai.js 既不在 app/static，也没有服务端路由。
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app"
SRC = ROOT / "frontend" / "src"
STATIC = APP / "static"

ADMIN_WEB_PY = (APP / "admin_web.py").read_text(encoding="utf-8")
WEBAPI_PY = (APP / "webapi.py").read_text(encoding="utf-8")


def admin_sources():
    return sorted(p for p in SRC.rglob("*") if p.suffix in (".ts", ".vue") and p.is_file())


class ScopeTests(unittest.TestCase):
    def test_no_window_assignments_in_app_sources(self):
        hits = []
        for path in admin_sources():
            text = path.read_text(encoding="utf-8")
            code = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
            code = re.sub(r"(?m)//.*$", "", code)
            for m in re.finditer(r"window\.[A-Za-z_$][\w$]*\s*=(?!=)", code):
                hits.append(f"{path.name}: {m.group(0)}")
        self.assertEqual([], hits, "前端源码往 window 上赋值（应走模块导出）")

    def test_admin_web_has_no_inline_script(self):
        lines = [i for i, ln in enumerate(ADMIN_WEB_PY.splitlines(), 1)
                 if "<script" in ln and "src=" not in ln]
        self.assertEqual([], lines, "admin_web.py 出现内联 <script>")

    def test_no_legacy_page_scripts(self):
        for name in ("admin.js", "admin-tabs.js", "admin-stats.js", "admin-junk.js",
                     "admin-ai.js", "tg-login.js", "trash.js", "similar.js"):
            self.assertFalse((STATIC / name).exists(), f"app/static/{name} 还在")
            self.assertNotIn(f"@web_app.get('/{name}'", WEBAPI_PY, f"/{name} 路由还在")

    def test_scanners_are_not_vacuous(self):
        self.assertTrue(re.search(r"window\.foo\s*=(?!=)", "window.foo = 1"))
        self.assertFalse(re.search(r"window\.foo\s*=(?!=)", "window.foo = 1".replace("=", "==")))


class CategoryRowSingleSourceTests(unittest.TestCase):
    """分类行模板只有 CategoriesPage.vue 一处来源（旧 Python/JS 双源已删除）。"""

    def setUp(self):
        self.page = (SRC / "pages" / "admin" / "CategoriesPage.vue").read_text(encoding="utf-8")

    def test_row_markup_has_one_builder(self):
        self.assertEqual(1, self.page.count('class="category-row ui-card"'),
                         "分类行模板出现了第二个来源")
        self.assertIn("v-for", self.page, "分类行应由 v-for 渲染同一份模板")

    def test_row_keeps_accessibility_wiring(self):
        self.assertIn("aria-labelledby", self.page, "分类行缺 aria-labelledby 接线")
        self.assertIn("category-title-", self.page, "分类标题 id 命名丢了")

    def test_blank_row_is_added_by_state_not_template_clone(self):
        self.assertIn("function addRow", self.page)
        self.assertIn("rows.value.push(", self.page)
        self.assertNotIn("insertAdjacentHTML", self.page)
        self.assertNotIn("category-row-tpl", self.page)


if __name__ == "__main__":
    unittest.main()
