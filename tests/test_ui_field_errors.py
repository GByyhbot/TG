# -*- coding: utf-8 -*-
"""批次 3 · M36 表单字段级错误语义的护栏测试（Vue 版）。

顶部 `.notice` 只能说明「这次提交失败了」，读屏用户仍要在表单里逐个字段摸哪个错了。
批次 2 控制台 Vue 化后，本文件钉住同一组语义在新实现里的落点：

- 分类配置：把服务端「第 N 行 名称/目录名/来源」文案翻译成对应 input 的
  `aria-invalid` + `aria-describedby`，并渲染同 id 的字段说明（`parseFieldError`
  在 frontend/src/admin/format.ts，与旧后端实现同口径）；
- API 管理：服务端错误与浏览器原生校验（required / pattern）共用 `#err-api-key`；
- 控制台登录：错误响应的两个凭证字段一起标 invalid，说明指回 `#error`。
"""
import asyncio
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "frontend", "src")


def read(*parts):
    with open(os.path.join(SRC, *parts), encoding="utf-8") as fh:
        return fh.read()


FORMAT_TS = read("admin", "format.ts")
CATEGORIES = read("pages", "admin", "CategoriesPage.vue")
API_PAGE = read("pages", "admin", "ApiPage.vue")
ADMIN_LOGIN = read("pages", "AdminLogin.vue")


class ParseFieldErrorTests(unittest.TestCase):
    """字段级错误的解析口径与后端 parse_field_error 相同（行号 + 字段名）。"""

    def test_locates_row_and_field(self):
        self.assertIn("export function parseFieldError", FORMAT_TS)
        for needle in ("'category'", "'name'", "'sources'", "第"):
            self.assertIn(needle, FORMAT_TS, f"parseFieldError 口径丢了 {needle}")

    def test_unmappable_errors_stay_top_level(self):
        self.assertIn("return null", FORMAT_TS, "无法定位的错误必须落回顶部通知")


class CategoryPageFieldTests(unittest.TestCase):
    def test_each_field_has_aria_invalid_and_describedby(self):
        for field in ("name", "category"):
            self.assertIn(f":aria-invalid=\"fieldErrorOf(row, '{field}') ? 'true' : undefined\"", CATEGORIES)
            self.assertIn(f":aria-describedby=\"fieldErrorOf(row, '{field}') ? `err-{field}-${{i}}` : undefined\"",
                          CATEGORIES)
        self.assertIn(':id="`err-name-${i}`"', CATEGORIES)
        self.assertIn(':id="`err-category-${i}`"', CATEGORIES)

    def test_error_note_pairs_both_classes(self):
        self.assertIn('class="ui-help ui-field-error" role="alert"', CATEGORIES)

    def test_save_error_is_translated_to_field_when_possible(self):
        self.assertIn("parseFieldError", CATEGORIES)
        self.assertIn("loadErrorField", CATEGORIES)


class ApiPanelFieldTests(unittest.TestCase):
    def test_server_error_lands_on_key_input(self):
        self.assertIn('id="api-key-input"', API_PAGE)
        self.assertIn(":aria-invalid=\"errorText ? 'true' : undefined\"", API_PAGE)
        self.assertIn(":aria-describedby=\"errorText ? 'err-api-key' : undefined\"", API_PAGE)

    def test_error_node_exists_even_without_error(self):
        self.assertIn('id="err-api-key"', API_PAGE)
        self.assertIn(':hidden="!errorText"', API_PAGE, "错误节点必须常驻（客户端镜像需要写文字）")

    def test_client_mirror_wired(self):
        # 输入时清掉旧的字段错误；服务端错误与本地 validate() 共用同一条 errorText
        self.assertIn('@input="errorText = \'\'"', API_PAGE)
        self.assertIn("errorText", API_PAGE)
        self.assertIn("function validate", API_PAGE)


class LoginPageFieldTests(unittest.IsolatedAsyncioTestCase):
    """登录失败时两个凭证字段一起标 invalid，说明指回 #error（后端返回 JSON 错误）。"""

    async def test_login_failure_returns_json_error_and_page_marks_credentials(self):
        # 页面侧：两个 input 都在 errorShow 时标 invalid + describedby=error
        for element_id in ('id="username"', 'id="password"'):
            self.assertIn(element_id, ADMIN_LOGIN)
        self.assertEqual(2, ADMIN_LOGIN.count(":aria-invalid=\"errorShow ? 'true' : undefined\""))
        self.assertEqual(2, ADMIN_LOGIN.count(":aria-describedby=\"errorShow ? 'error' : undefined\""))
        self.assertIn('id="error"', ADMIN_LOGIN)

    async def test_login_json_failure_shape(self):
        """后端 POST /admin/login（JSON 模式）失败返回 ok:false + error 文案。"""
        from app.admin_web import build_admin_router

        class _Stub:
            username = "admin"
            password = "stub-password"

            def session_csrf(self, _credential):
                return "token"

            def _auth_blocked(self, _address):
                return False

            def _authorized(self, _header):
                return False

            def _clear_auth_failures(self, _address):
                pass

            def _record_auth_failure(self, _address):
                pass

        router = build_admin_router(_Stub())
        endpoint = next(r.endpoint for r in router.routes
                        if getattr(r, "path", "") == "/admin/login" and "POST" in r.methods)
        from starlette.requests import Request

        body = b"username=admin&password=wrong"

        async def receive():
            return {"type": "http.request", "body": body, "more_body": False}

        request = Request({
            "type": "http", "http_version": "1.1", "method": "POST", "path": "/admin/login",
            "raw_path": b"/admin/login", "root_path": "", "scheme": "http",
            "query_string": b"", "headers": [
                (b"host", b"testserver"),
                (b"content-type", b"application/x-www-form-urlencoded"),
                (b"x-requested-with", b"fetch"),
                (b"accept", b"application/json"),
            ],
            "server": ("testserver", 80), "client": ("127.0.0.1", 4321),
        }, receive)
        response = endpoint(request)
        if asyncio.iscoroutine(response):
            response = await response
        payload = response.body.decode("utf-8")
        self.assertIn("用户名或密码错误", payload)
        self.assertIn('"ok"', payload)


class FieldErrorCssTests(unittest.TestCase):
    def test_rules_use_tokens(self):
        css = read("styles", "ui.css")
        self.assertIn(".ui-help.ui-field-error", css)
        self.assertIn("border-color: var(--danger); }", css)
        self.assertIn("input:user-invalid", css)

    def test_invalid_input_rule_beats_admin_form_chrome(self):
        """admin.css 的 `.api-key-row input` 同为 0-1-1 且后加载，选择器必须再压一档。"""
        import re
        css = re.sub(r"/\*.*?\*/", "", read("styles", "ui.css"), flags=re.S)
        block = re.search(r"([^{}]*aria-invalid[^{}]*)\{([^}]*)\}", css)
        self.assertIsNotNone(block, "找不到 aria-invalid 规则")
        selector, body = block.group(1), block.group(2)
        for part in [s.strip() for s in selector.split(",") if "input" in s]:
            self.assertIn(':not([type="checkbox"])', part)
        self.assertIn("var(--danger)", body)


if __name__ == "__main__":
    unittest.main()
