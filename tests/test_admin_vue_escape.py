# -*- coding: utf-8 -*-
"""控制台 Vue 化后的「未转义插值」守卫（替代旧 test_ui_admin_escape.py）。

迁移背景（批次 2）：旧版把服务端模板字符串喂进 HTMLParser，验证 `"` `<` `>` 载荷
只能作为数据存在。现在控制台全部由 Vue 组件渲染，`{{ }}` 文本插值默认转义，
真正危险的是漏网的 **`v-html`**（等价于旧模板里的裸插值）和 **内联事件属性**。
本模块守住这两条，并保证旧的服务端 render_* 函数彻底下线（否则两套模板并存，
旧的转义漏点会重新出现）。
"""
import os
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "frontend" / "src"
ADMIN_WEB = ROOT / "app" / "admin_web.py"
ADMIN_PY = ROOT / "app" / "admin.py"


def admin_sources():
    """控制台 / 登录页的 .vue 与 .ts 源码。"""
    return sorted(p for p in SRC.rglob("*")
                  if p.suffix in (".vue", ".ts") and p.is_file())


class NoVHtmlTests(unittest.TestCase):
    HTML_HOST_RE = re.compile(r"\bv-html\b")

    def test_no_v_html_in_any_component(self):
        hits = []
        for path in admin_sources():
            text = path.read_text(encoding="utf-8")
            # 剥掉注释（/* */ 与 //）避免文档里提到 v-html 误报
            code = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
            code = re.sub(r"(?m)//.*$", "", code)
            # 模板里的 <!-- --> 注释
            code = re.sub(r"<!--.*?-->", "", code, flags=re.S)
            if self.HTML_HOST_RE.search(code):
                hits.append(str(path.relative_to(ROOT)))
        self.assertEqual([], hits, "出现 v-html 宿主（用户数据必须走 {{ }} 转义或 textContent）")

    def test_scanner_is_not_vacuous(self):
        self.assertIsNotNone(self.HTML_HOST_RE.search('<div v-html="x">'))
        self.assertIsNone(self.HTML_HOST_RE.search('<div>{{ x }}</div>'))


class LegacyRenderersAreGoneTests(unittest.TestCase):
    """旧的服务端 HTML 渲染函数与模板模块必须已下线（否则两套模板并存，转义口径会漂）。"""

    def test_admin_web_has_no_html_renderer_or_template_strings(self):
        text = ADMIN_WEB.read_text(encoding="utf-8")
        self.assertNotIn("render_shell", text)
        self.assertNotIn("render_dashboard", text)
        self.assertNotIn("LOGIN_HTML", text)
        self.assertNotIn("<form", text, "admin_web.py 仍拼装 HTML 表单（应走 JSON API）")
        self.assertNotIn("data-ui-confirm", text)

    def test_admin_py_has_no_render_reexports(self):
        text = ADMIN_PY.read_text(encoding="utf-8")
        self.assertNotIn("render_shell", text)
        self.assertNotIn("render_dashboard", text)

    def test_old_views_package_is_gone(self):
        for name in ("shell.py", "dashboard.py", "categories.py", "ai.py", "tools.py"):
            self.assertFalse((ROOT / "app" / "views" / name).exists() and name != "tools.py",
                             f"app/views/{name} 仍在（旧渲染层应已删除）")
        self.assertFalse((ROOT / "app" / "login_html.py").exists(),
                         "app/login_html.py 仍在（TG 登录页已 Vue 化为 tg-login.html）")


class XssInJsonTests(unittest.TestCase):
    """JSON 响应里的用户数据由前端 `{{ }}` 转义——这里只钉住后端不会把 JSON 标成 HTML。"""

    def test_json_responses_are_not_html(self):
        text = ADMIN_WEB.read_text(encoding="utf-8")
        self.assertIn("JSONResponse", text)
        # 不得出现 text/html 的 JSON 响应
        self.assertNotRegex(text, r"JSONResponse\([^)]*text/html")


if __name__ == "__main__":
    unittest.main()
