# -*- coding: utf-8 -*-
"""批次 4 · M11/M12 JS 工程化护栏。

M11 之前：`app/static/admin.js` 把 17 个函数与 `form` / `dirty` / `PICKER_DATA` 直接挂在
window 上（`form`、`running`、`api` 都是常见名，任何后加载的脚本都能撞名，也开不了 CSP）；
图库统计 / 图库检测 / AI 分类三页共 432 行 JS 写在 `app/admin.py` 的 f-string 里，
每个 `{` 都得翻倍——2026-11-22 的整页 500（`{danger:true}` 少写一层花括号）就是这个机制的产物。
现在 admin.js 是单文件 IIFE，不向 window 出口；按钮通过 data-* 与事件委派接线。

M12 之前：分类行有两份 DOM 模板（Python 逐行渲染 + admin.js `addRow()` 的字符串），
两边已经漂了——JS 版没有 `aria-labelledby`、颜色占位写成 `#00`。现在只有
`_category_row_html()` 一个来源，新增行改由 `<template id="category-row-tpl">` + clone。
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app"
STATIC = APP / "static"

# Phase 3 视图层拆分：合并 admin.py 与 views/ 渲染源
ADMIN_PY = chr(10).join(p.read_text(encoding="utf-8") for p in
                      [(APP / "admin.py"), *sorted((APP / "views").glob("*.py"))])
ADMIN_WEB_PY = (APP / "admin_web.py").read_text(encoding="utf-8")
WEBAPI_PY = (APP / "webapi.py").read_text(encoding="utf-8")
ADMIN_JS = (STATIC / "admin.js").read_text(encoding="utf-8")
# M11 外移出去的三个页内脚本
PAGE_SCRIPTS = ("admin-stats.js", "admin-junk.js", "admin-ai.js")
PAGE_JS = {name: (STATIC / name).read_text(encoding="utf-8") for name in PAGE_SCRIPTS}


def top_level_decls(js):
    """第 0 列的 var/let/const/function——IIFE 之外的声明才会落到 window 上。"""
    return re.findall(r"^(?:var|let|const|function)\b", js, re.M)


def inline_script_lines(text):
    """带 `<script` 却不带 `src=` 的行号：admin.py 里出现即内联脚本回退。"""
    return [i for i, line in enumerate(text.splitlines(), 1)
            if "<script" in line and "src=" not in line]


class AdminJsScopeTests(unittest.TestCase):
    def test_admin_js_is_one_iife(self):
        self.assertRegex(ADMIN_JS, r"(?:^|\n)\s*\(function \(\) \{\n'use strict';")
        self.assertTrue(ADMIN_JS.rstrip().endswith("})();"), "admin.js 的 IIFE 收口被拆掉了")

    def test_no_globals_are_exported(self):
        self.assertEqual([], re.findall(r"^\s*window\.([A-Za-z_$][\w$]*)\s*=", ADMIN_JS, re.M))

    def test_markup_actions_are_wired_without_inline_handlers(self):
        actions = set(re.findall(r'data-tg-admin-action="([\w-]+)"', ADMIN_PY + ADMIN_WEB_PY))
        self.assertEqual({'remove-row', 'open-channel-picker', 'batch-enable', 'batch-disable',
                          'toggle-disabled', 'add-row'}, actions)
        for action in actions:
            self.assertIn(f"case '{action}':", ADMIN_JS)
        self.assertNotRegex(ADMIN_PY + ADMIN_WEB_PY, r'\bon(?:click|submit)=')

    def test_moved_page_scripts_leak_no_globals(self):
        for name, js in PAGE_JS.items():
            self.assertEqual([], top_level_decls(js), f"{name} 顶层还有声明，会挂到 window")
            self.assertRegex(js, r"(?:^|\n)\s*\(function\s*\(\s*\)\s*\{", f"{name} 不是 IIFE")
            self.assertTrue(js.rstrip().endswith("})();"), f"{name} 的 IIFE 没收口")
            self.assertEqual([], re.findall(r"window\.[A-Za-z_$][\w$]*\s*=(?!=)", js),
                             f"{name} 又往 window 上挂东西（读共享层可以，写不行）")


class NoInlineScriptTests(unittest.TestCase):
    def test_admin_py_has_no_script_body(self):
        # 每个 `<script` 都必须同带 src：出现不带 src 的标签，就有人把 JS 塞回了 f-string
        # （花括号要翻倍 = 整页 500 的历史根因，见 tests/test_admin_page_routes.py）。
        offenders = [(i, ADMIN_PY.splitlines()[i - 1].strip()[:90])
                     for i in inline_script_lines(ADMIN_PY)]
        self.assertEqual([], offenders)

    def test_doubled_braces_only_survive_in_confirm_handlers(self):
        lines = [(i, ln.strip()) for i, ln in enumerate(ADMIN_PY.splitlines(), 1) if "{{" in ln]
        self.assertLessEqual(len(lines), 7,
                             "花括号翻倍点变多了：" + "\n".join(f"{n}: {t[:90]}" for n, t in lines))
        for n, text in lines:
            self.assertTrue("uiConfirm" in text or "pattern=" in text,
                            f"admin.py:{n} 的 {{{{ 既不属弹窗参数也不属正则，应改走静态脚本：{text[:90]}")

    def test_page_script_helper_versions_by_content(self):
        self.assertIn("def page_script(name):", ADMIN_PY)
        body = ADMIN_PY.split("def page_script(name):", 1)[1].split("\n\n\n", 1)[0]
        self.assertIn("_static_rev(name)", body)
        self.assertIn('<script src="/{name}?v=', body)
        for name in PAGE_SCRIPTS:
            self.assertIn(f'page_script("{name}")', ADMIN_PY, f"{name} 没有被任何页面引用")

    def test_moved_scripts_have_routes(self):
        for name in PAGE_SCRIPTS:
            self.assertIn(f"@web_app.get('/{name}'", WEBAPI_PY, f"/{name} 缺路由")
            self.assertIn(f"_serve_static('{name}', 'application/javascript; charset=utf-8')",
                          WEBAPI_PY, f"/{name} 的路由没走 _serve_static")

    def test_scanners_are_not_vacuous(self):
        legacy = '    body = f"""<script>\n      var x = 1;\n    </script>"""\n'
        self.assertEqual([1], inline_script_lines(legacy), "内联脚本回退本该被抓到")
        self.assertEqual(["function"], top_level_decls("function leak(){}\n  var inner = 1;\n"),
                         "全局泄漏扫描本该抓到顶层 function")


class CategoryRowSingleSourceTests(unittest.TestCase):
    def test_row_markup_has_exactly_one_builder(self):
        self.assertEqual(1, ADMIN_PY.count('<section class="category-row"'),
                         "分类行出现了第二个 DOM 来源")
        builder = ADMIN_PY.split("def _category_row_html(", 1)[1]
        self.assertIn('<section class="category-row"', builder.split("def ", 1)[0],
                      "唯一的行模板不在 _category_row_html() 里")
        self.assertRegex(ADMIN_PY, r"_category_row_html\(\s*\n\s*index=index",
                         "_build_category_rows 没把行委托给单一来源")

    def test_blank_row_comes_from_a_template(self):
        self.assertEqual(1, ADMIN_PY.count('id="category-row-tpl"'))
        self.assertIn("<template id=\"category-row-tpl\">{_category_row_html()}</template>", ADMIN_PY)

    def test_admin_js_clones_the_template_instead_of_building_html(self):
        self.assertNotIn("<section", ADMIN_JS, "admin.js 里又出现了行模板字符串")
        self.assertIn("document.getElementById('category-row-tpl')", ADMIN_JS)
        self.assertIn("tpl.content.firstElementChild.cloneNode(true)", ADMIN_JS)
        self.assertNotIn("insertAdjacentHTML", ADMIN_JS)

    def test_added_row_keeps_the_accessibility_wiring(self):
        # 旧 JS 模板少写的 aria-labelledby，现在由同一个来源保证
        from app.admin import render_categories_page
        page = render_categories_page(
            [{"name": "示例", "category": "coser", "sources": ["@c"], "enabled": True}], "csrf")
        tpl = page.split('<template id="category-row-tpl">', 1)[1].split("</template>", 1)[0]
        self.assertIn('<section class="category-row" aria-labelledby="category-title-0">', tpl)
        self.assertIn('data-tg-admin-action="remove-row"', tpl)
        self.assertIn('data-tg-admin-action="open-channel-picker"', tpl)
        rows = re.findall(r'<section class="category-row"', page)
        self.assertEqual(2, len(rows), "一行数据 + 一份模板")


if __name__ == "__main__":
    unittest.main()
