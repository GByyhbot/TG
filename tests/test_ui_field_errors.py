# -*- coding: utf-8 -*-
"""批次 3 · M36 表单字段级错误语义的护栏测试。

顶部 `.notice` 只能说明「这次提交失败了」，读屏用户仍要在表单里逐个字段摸哪个错了。
本模块钉住三处把错误落到字段上的实现：
- 分类配置：把服务端「第 N 行 名称/目录名/来源」文案翻译成对应 input 的
  `aria-invalid` + `aria-describedby`，并渲染同 id 的字段说明；
- API 管理：服务端错误与浏览器原生校验（required / pattern）共用 `#err-api-key`；
- 控制台登录：错误响应的两个凭证字段一起标 invalid，说明指回 `#error`。
"""
import asyncio
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

from app.admin import (  # noqa: E402
    _build_category_rows,
    field_error_attrs,
    parse_field_error,
    render_api_page,
    render_categories_page,
    render_field_error,
)

CHANNELS = [
    {"name": "高清", "category": "hd", "enabled": True, "sources": ["@one"]},
    {"name": "人像", "category": "portrait", "enabled": True, "sources": ["@two"]},
]

ATTRS = 'aria-invalid="true" aria-describedby="err-'
# 登录页的说明节点就是顶部 #error，没有 err- 前缀的字段节点
LOGIN_ATTRS = 'aria-invalid="true" aria-describedby="error"'


def _ui_css():
    with open(os.path.join(ROOT, "app", "static", "ui.css"), encoding="utf-8") as fh:
        return fh.read()


class ParseFieldErrorTests(unittest.TestCase):
    def test_locates_row_and_field(self):
        self.assertEqual(parse_field_error("第 2 行目录名无效：包含非法字符"), (1, "category"))
        self.assertEqual(parse_field_error("第 1 行名称不能为空"), (0, "name"))
        self.assertEqual(parse_field_error("第 3 行来源格式错误"), (2, "sources"))

    def test_unmappable_errors_stay_top_level(self):
        self.assertEqual(parse_field_error("页面已过期，请刷新后重试。"), (None, ""))
        self.assertEqual(parse_field_error(""), (None, ""))
        self.assertEqual(parse_field_error(None), (None, ""))

    def test_attrs_only_when_message_present(self):
        self.assertEqual(field_error_attrs("name-0", ""), "")
        self.assertIn(ATTRS + 'name-0"', field_error_attrs("name-0", "第 1 行名称不能为空"))
        self.assertEqual(render_field_error("name-0", ""), "")


class CategoryRowFieldTests(unittest.TestCase):
    def test_error_marks_only_the_matching_field(self):
        rows = _build_category_rows(CHANNELS, None, "第 2 行目录名无效：不能包含斜杠")
        self.assertNotIn("aria-invalid", rows[0])
        self.assertIn(ATTRS + 'category-1"', rows[1])
        self.assertIn('id="err-category-1"', rows[1])
        self.assertNotIn(ATTRS + 'name-1"', rows[1])
        self.assertNotIn(ATTRS + 'sources-1"', rows[1])

    def test_each_row_keeps_its_own_index(self):
        rows = _build_category_rows(CHANNELS, None, "第 1 行名称不能为空")
        self.assertIn(ATTRS + 'name-0"', rows[0])
        self.assertNotIn("aria-invalid", rows[1])

    def test_without_error_nothing_is_marked(self):
        rows = _build_category_rows(CHANNELS, None)
        self.assertEqual([row for row in rows if "aria-invalid" in row], [])
        self.assertEqual([row for row in rows if "ui-field-error" in row], [])

    def test_message_is_escaped_in_field_note(self):
        rows = _build_category_rows(CHANNELS, None, "第 1 行名称含 <script>alert(1)</script>")
        joined = "".join(rows)
        self.assertNotIn("<script>alert(1)</script>", joined)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", joined)


class CategoryPageRenderTests(unittest.TestCase):
    def test_page_carries_field_error_for_bad_directory(self):
        page = render_categories_page(CHANNELS, "token", error="第 1 行目录名无效：不能为空")
        self.assertIn(ATTRS + 'category-0"', page)
        self.assertIn('<small class="ui-help ui-field-error" role="alert" id="err-category-0">', page)
        self.assertIn("第 1 行目录名无效：不能为空", page)

    def test_clean_page_has_no_invalid_state(self):
        self.assertNotIn("aria-invalid", render_categories_page(CHANNELS, "token"))


class ApiPanelFieldTests(unittest.TestCase):
    def test_server_error_lands_on_key_input(self):
        page = render_api_page("token", error="API Key 长度不足")
        self.assertRegex(page, r'id="api-key-input"[^>]*aria-invalid="true"')
        self.assertIn('id="err-api-key"', page)

    def test_error_node_exists_even_without_error(self):
        # 客户端镜像需要节点常驻，否则 `invalid` 事件无处写文字
        page = render_api_page("token")
        self.assertIn('id="err-api-key"', page)
        self.assertNotIn('aria-invalid="true"', page)

    def test_client_mirror_wired(self):
        # M11：这段绑定从 API 页的内联 <script> 并进 admin.js（该页本就加载它）。
        page = render_api_page("token")
        self.assertIn('src="/admin.js?v=', page)
        with open(os.path.join(ROOT, "app", "static", "admin.js"), encoding="utf-8") as fh:
            admin_js = fh.read()
        self.assertIn("addEventListener('invalid'", admin_js)
        self.assertIn("addEventListener('input'", admin_js)
        self.assertIn("aria-describedby", admin_js)


class _StubServer:
    username = "admin"
    password = "stub-password"
    csrf_token = "token"

    def session_csrf(self, _credential):
        return self.csrf_token


    def _auth_blocked(self, address):
        return False

    def _authorized(self, header):
        return False

    def _clear_auth_failures(self, address):
        pass

    def _record_auth_failure(self, address):
        pass

    def _load_tag_rules(self):
        return []


def _make_login_request(body=b""):
    from starlette.requests import Request

    delivered = False

    async def receive():
        nonlocal delivered
        if delivered:
            return {"type": "http.request", "body": b"", "more_body": False}
        delivered = True
        return {"type": "http.request", "body": body, "more_body": False}

    return Request(
        {
            "type": "http",
            "http_version": "1.1",
            "scheme": "http",
            "path": "/admin/login",
            "raw_path": b"/admin/login",
            "query_string": b"",
            "method": "POST" if body else "GET",
            "headers": [(b"host", b"test")],
            "client": ("127.0.0.1", 1234),
            "server": ("test", 80),
        },
        receive,
    )


def _login_endpoints():
    from app.admin_web import build_admin_router

    router = build_admin_router(_StubServer())
    found = {}
    for route in router.routes:
        if route.path == "/admin/login":
            for method in route.methods:
                if method != "HEAD":
                    found[method] = route.endpoint
    return found


async def _call(endpoint, request):
    result = endpoint(request)
    if asyncio.iscoroutine(result):
        result = await result
    return result


class LoginPageFieldTests(unittest.IsolatedAsyncioTestCase):
    """登录页的字段语义只能从路由出口验证：`_login_page` 是 build_admin_router 的闭包。"""

    async def test_login_page_marks_credentials_on_failure(self):
        endpoints = _login_endpoints()
        body = b"username=admin&password=wrong"
        response = await _call(endpoints["POST"], _make_login_request(body))
        page = response.body.decode("utf-8")
        self.assertEqual(response.status_code, 200)
        self.assertIn("用户名或密码错误", page)
        # 「用户名或密码错误」不指明是哪一个，所以两个凭证字段一起标
        self.assertEqual(page.count(LOGIN_ATTRS), 2)
        # 告警条本身必须可见：哨兵脚本被同一次 replace 抹平过，条件是恒假的
        self.assertIn('<div class="error show" id="error"', page)

    async def test_fresh_login_page_has_no_leftover_placeholder(self):
        endpoints = _login_endpoints()
        response = await _call(endpoints["GET"], _make_login_request())
        page = response.body.decode("utf-8")
        self.assertNotIn("__CRED_ATTRS__", page)
        self.assertNotIn("__ERROR__", page)
        self.assertNotIn("aria-invalid", page)
        self.assertNotIn("class=\"error show\"", page)


class FieldErrorCssTests(unittest.TestCase):
    def test_rules_use_tokens(self):
        css = _ui_css()
        self.assertIn(".ui-help.ui-field-error { color: var(--danger); }", css)
        self.assertIn("border-color: var(--danger); }", css)
        self.assertIn("input:user-invalid", css)

    def test_invalid_input_rule_beats_admin_form_chrome(self):
        """admin.css 的 `.api-key-row input` 同为 0-1-1 且后加载，选择器必须再压一档。"""
        css = re.sub(r"/\*.*?\*/", "", _ui_css(), flags=re.S)
        block = re.search(r"([^{}]*aria-invalid[^{}]*)\{([^}]*)\}", css)
        self.assertIsNotNone(block, "找不到 aria-invalid 规则")
        selector, body = block.group(1), block.group(2)
        for part in [s.strip() for s in selector.split(",") if "input" in s]:
            self.assertIn(':not([type="checkbox"])', part)
        self.assertIn("var(--danger)", body)

    def test_error_note_always_pairs_both_classes(self):
        """.ui-help.ui-field-error 靠两个类叠加权重，只写一个就退回 .field>small 的灰色。"""
        rows = _build_category_rows(CHANNELS, None, "第 1 行名称不能为空")
        self.assertIn('class="ui-help ui-field-error"', "".join(rows))
        panel = render_api_page("token", error="API Key 格式不对")
        self.assertIn('class="ui-help ui-field-error" role="alert" id="err-api-key"', panel)


if __name__ == "__main__":
    unittest.main()
