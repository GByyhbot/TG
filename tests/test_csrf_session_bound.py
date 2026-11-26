# -*- coding: utf-8 -*-
"""M-09：CSRF 令牌必须绑定当前会话，而不是进程里人人在用的同一个字符串。

改前 `app/admin.py` 在 `__init__` 里 `self.csrf_token = secrets.token_urlsafe(32)`：
一次进程启动生成一个，所有浏览器、所有会话、重新登录前后都拿到同一个值。因此只要它
从任何一处泄露（访问日志、被缓存的页面、某个长期开着的页签、别的 XSS 点），攻击者
在进程整个生命周期内都能伪造写请求——而且受害者重新登录也不会让它失效。

现在令牌 = HMAC(进程种子, 会话凭据)。服务端依旧无状态（不建 session→token 表），
但取值随会话变化：重新登录换、会话过期即失效、进程重启即失效。
`tests/test_admin_*` 里的桩 server 仍返回常量令牌，真正的绑定由本模块用
`AdminServer.session_csrf` 与真实路由来验。

只用 stdlib + 已 pin 的 fastapi/starlette，候选镜像门禁可跑。
"""
import ast
import asyncio
import base64
import os
import secrets
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SESSION_COOKIE = "tg_admin_session"
PASSWORD = "csrf-test-password"
CREDENTIAL = "Basic " + base64.b64encode(("admin:%s" % PASSWORD).encode()).decode("ascii")
OTHER_CREDENTIAL = "Basic " + base64.b64encode(b"admin:another-password").decode("ascii")


def make_server():
    from app.admin import AdminServer
    temp = tempfile.TemporaryDirectory()
    server = AdminServer({}, Path(temp.name) / "config.yaml", Path(temp.name) / "data", None, None)
    server._temp = temp
    return server


def make_request(headers=None, method="GET", path="/admin", body=b""):
    from starlette.requests import Request

    delivered = False

    async def receive():
        nonlocal delivered
        if delivered:
            return {"type": "http.request", "body": b"", "more_body": False}
        delivered = True
        return {"type": "http.request", "body": body, "more_body": False}

    return Request({
        "type": "http", "http_version": "1.1", "method": method, "path": path,
        "raw_path": path.encode(), "root_path": "", "scheme": "http", "query_string": b"",
        "headers": [(k.lower().encode("latin-1"), str(v).encode("latin-1"))
                    for k, v in (headers or {}).items()],
        "server": ("testserver", 80), "client": ("127.0.0.1", 4321),
    }, receive)


class DerivationTests(unittest.TestCase):
    def setUp(self):
        self.server = make_server()
        self.addCleanup(self.server._temp.cleanup)

    def test_credential_bound_and_stable(self):
        first = self.server.session_csrf(CREDENTIAL)
        self.assertEqual(first, self.server.session_csrf(CREDENTIAL))
        self.assertEqual(64, len(first))
        int(first, 16)                       # 十六进制摘要，能直接进 HTML 属性

    def test_sessions_get_different_tokens(self):
        self.assertNotEqual(self.server.session_csrf(CREDENTIAL),
                            self.server.session_csrf(OTHER_CREDENTIAL))

    def test_token_does_not_leak_the_credential(self):
        token = self.server.session_csrf(CREDENTIAL)
        self.assertNotIn(PASSWORD, token)
        self.assertNotIn("Basic", token)

    def test_missing_credential_has_no_token(self):
        for blank in ("", None):
            self.assertEqual("", self.server.session_csrf(blank))

    def test_re_login_rotates_the_token(self):
        """两次登录（cookie 里的过期时间戳不同）必须拿到不同的令牌。"""
        from app.common import make_session_token
        with patch.dict(os.environ, {"TG_ADMIN_PASSWORD": PASSWORD}):
            first = make_session_token("admin", 3600)
            second = make_session_token("admin", 7200)
        self.assertNotEqual(first, second)
        self.assertNotEqual(self.server.session_csrf(first), self.server.session_csrf(second))

    def test_restart_invalidates_previous_tokens(self):
        replacement = make_server()
        self.addCleanup(replacement._temp.cleanup)
        self.assertNotEqual(self.server.session_csrf(CREDENTIAL),
                            replacement.session_csrf(CREDENTIAL))

    def test_no_process_wide_token_attribute(self):
        self.assertFalse(hasattr(self.server, "csrf_token"),
                         "又导出了一份全进程共用的静态令牌，会话绑定就形同不存在")
        self.assertTrue(isinstance(self.server.csrf_seed, str) and len(self.server.csrf_seed) >= 32)

    def test_assertions_are_not_vacuous(self):
        # 反证：静态令牌形态必须被上面几条抓到。
        class Legacy:
            csrf_token = secrets.token_urlsafe(32)

            def session_csrf(self, credential):
                return self.csrf_token
        legacy = Legacy()
        self.assertEqual(legacy.session_csrf(CREDENTIAL), legacy.session_csrf(OTHER_CREDENTIAL))
        self.assertTrue(hasattr(legacy, "csrf_token"))


class RouteEnforcementTests(unittest.TestCase):
    """真实 `session_csrf` + 真实路由：证明"绑定会话"落在鉴权链上，而不只是函数里。"""

    class Stub:
        from app.admin import AdminServer as _AdminServer

        username = "admin"
        password = PASSWORD
        session_csrf = _AdminServer.session_csrf

        def __init__(self):
            self.csrf_seed = secrets.token_urlsafe(32)
            self.deleted = []

        def _auth_blocked(self, _address):
            return False

        def _authorized(self, _header):
            return True

        def _clear_auth_failures(self, _address):
            pass

        def _record_auth_failure(self, _address):
            pass

        def _delete_ai_label(self, label):
            self.deleted.append(label)

    def setUp(self):
        from app.admin_web import build_admin_router
        # 会话 cookie 用 admin 密码签名，`admin_session_secret()` 每次调用都读环境变量，
        # 所以补丁必须覆盖整个用例：签发 cookie 与路由校验要在同一个密钥下。
        patcher = patch.dict(os.environ, {"TG_ADMIN_PASSWORD": PASSWORD})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.server = self.Stub()
        self.router = build_admin_router(self.server)

    def endpoint(self, path, method):
        for route in self.router.routes:
            if route.path == path and method in route.methods:
                return route.endpoint
        raise AssertionError("route missing: %s %s" % (method, path))

    def call(self, handler, request):
        """H-07 之后部分 GET 处理器是同步 def，直接返回 Response。"""
        result = handler(request)
        return asyncio.run(result) if asyncio.iscoroutine(result) else result

    def post_delete(self, token, headers=None):
        base = {"content-type": "application/x-www-form-urlencoded"}
        if headers is None:
            base["authorization"] = CREDENTIAL
        base.update(headers or {})
        response = asyncio.run(self.endpoint("/admin/ai-label/delete", "POST")(
            make_request(base, method="POST", body=b"csrf=" + token.encode() + b"&label=cat")))
        return response

    def location(self, response):
        from urllib.parse import unquote
        return unquote(response.headers["location"])

    def test_own_session_token_is_accepted(self):
        response = self.post_delete(self.server.session_csrf(CREDENTIAL))
        self.assertEqual(303, response.status_code)
        self.assertIn("deleted=1", self.location(response))
        self.assertEqual(["cat"], self.server.deleted)

    def test_foreign_session_token_is_rejected(self):
        stolen = self.server.session_csrf(OTHER_CREDENTIAL)
        response = self.post_delete(stolen)
        self.assertEqual(303, response.status_code)
        self.assertIn("页面已过期", self.location(response))
        self.assertEqual([], self.server.deleted, "CSRF 失败却仍然执行了写操作")

    def test_missing_credential_fails_closed(self):
        """`_authorized` 桩对任何请求都放行，但没有任何会话凭据时不该有令牌可用。"""
        response = self.post_delete(self.server.session_csrf(CREDENTIAL), headers={"authorization": ""})
        self.assertEqual(303, response.status_code)
        self.assertIn("页面已过期", self.location(response))
        self.assertEqual([], self.server.deleted)

    def test_empty_form_token_without_credential_is_rejected(self):
        """两边都空也算通过是 `_check_csrf` 最容易写错的地方，单独钉住。"""
        response = self.post_delete("", headers={"authorization": ""})
        self.assertIn("页面已过期", self.location(response))
        self.assertEqual([], self.server.deleted)

    def test_cookie_session_has_its_own_token(self):
        from app.common import make_session_token
        cookie = make_session_token("admin", 3600)
        response = self.post_delete(self.server.session_csrf(cookie),
                                    headers={"cookie": "%s=%s" % (SESSION_COOKIE, cookie),
                                             "authorization": ""})
        self.assertEqual(303, response.status_code)
        self.assertIn("deleted=1", self.location(response))

    def test_token_dies_with_the_session(self):
        """会话过期后，同一份 cookie 派生出来的旧令牌不再被接受。"""
        from app.common import make_session_token
        stale = make_session_token("admin", -1)     # 已过期
        fresh = make_session_token("admin", 3600)
        response = self.post_delete(self.server.session_csrf(stale),
                                    headers={"cookie": "%s=%s" % (SESSION_COOKIE, stale),
                                             "authorization": ""})
        self.assertIn("页面已过期", self.location(response))
        self.assertEqual([], self.server.deleted)
        self.assertNotEqual(self.server.session_csrf(stale), self.server.session_csrf(fresh))

    def test_csrf_endpoint_returns_the_session_token(self):
        """`/admin/csrf` 给前端 AJAX 用，同样只能给出本会话的令牌。"""
        response = self.call(self.endpoint("/admin/csrf", "GET"),
                             make_request({"authorization": CREDENTIAL}))
        import json
        self.assertEqual(self.server.session_csrf(CREDENTIAL),
                         json.loads(response.body.decode("utf-8"))["csrf"])
        other = self.call(self.endpoint("/admin/csrf", "GET"),
                          make_request({"authorization": OTHER_CREDENTIAL}))
        self.assertNotEqual(self.server.session_csrf(CREDENTIAL),
                            json.loads(other.body.decode("utf-8"))["csrf"])


class SourceRatchetTests(unittest.TestCase):
    def source(self, name):
        return (ROOT / "app" / name).read_bytes().decode("utf-8")

    def function_body(self, name, source):
        node = next(n for n in ast.walk(ast.parse(source))
                    if isinstance(n, ast.FunctionDef) and n.name == name)
        return ast.unparse(node)

    def attributes_assigned(self, source):
        return {node.attr for node in ast.walk(ast.parse(source))
                if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store)}

    def test_no_static_admin_token(self):
        assigned = self.attributes_assigned(self.source("admin.py"))
        self.assertNotIn("csrf_token", assigned,
                         "又给整个进程发了一份共用的 CSRF 令牌")
        self.assertIn("csrf_seed", assigned)

    def test_admin_web_no_longer_reads_a_global_token(self):
        self.assertEqual(0, self.source("admin_web.py").count("server.csrf_token"))

    def test_csrf_helper_is_request_scoped(self):
        source = self.source("admin_web.py")
        body = self.function_body("_check_csrf", source)
        self.assertIn("_csrf(request)", body)
        self.assertIn("if not expected", body, "空令牌会和服务端空串比对成功，等于不设防")
        self.assertNotIn("server.csrf_token", body)

    def test_derivation_is_hmac_of_the_credential(self):
        body = self.function_body("session_csrf", self.source("admin.py"))
        self.assertIn("hmac.new", body)
        self.assertIn("self.csrf_seed", body)
        self.assertIn("return \"\"", body.replace("'", '"'))

    def test_ratchets_are_not_vacuous(self):
        legacy = ('def _check_csrf(form):\n'
                  '    token = form.get("csrf", [""])[0]\n'
                  '    if not hmac.compare_digest(token, server.csrf_token):\n'
                  '        raise ValueError("x")\n')
        self.assertIn("server.csrf_token", self.function_body("_check_csrf", legacy))
        self.assertNotIn("_csrf(request)", self.function_body("_check_csrf", legacy))
        # 反证：静态令牌的赋值形态要被属性扫描认出来（文本匹配会被文档串误导）。
        legacy_init = ("class S:\n    def __init__(self):\n"
                       "        self.csrf_token = secrets.token_urlsafe(32)\n")
        self.assertIn("csrf_token", self.attributes_assigned(legacy_init))


if __name__ == "__main__":
    unittest.main()
