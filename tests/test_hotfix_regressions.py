# -*- coding: utf-8 -*-
"""批次 0 止血修复的回归测试（2026-11-24，对应 IMPROVEMENT_PLAN.md 批次 0）。

覆盖五处「本地全绿、线上必挂」的缺陷：
- H-01 webapi._rate_limit 缺 global：/api/random、/api/wallpaper、/api/image 每请求 500
- H-02 webapi.api_categories 引用未定义的 hidden：库中存在任一标签图即 500
- H-03 main.admin_status_snapshot 的 age_hours 未在 TG 掉线分支外初始化（源级护栏）
- H-05 admin_web._require_auth 对无凭证请求计数：过期会话会把打开的页签 IP 锁死
- H-08 admin.AdminServer._health 复用无龄检查的缓存：/healthz 冻结、主循环挂死不重启
"""
import asyncio
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

ROOT = Path(__file__).resolve().parent.parent


class RateLimitRegressionTests(unittest.TestCase):
    """H-01：限速字典重建赋值缺 global 时，首次调用即 UnboundLocalError。"""

    def test_rate_limit_two_calls_count_and_not_limited(self):
        from app import webapi

        webapi._RATE_BUCKETS.clear()
        try:
            self.assertFalse(webapi._rate_limit("10.9.8.7"))
            self.assertIn("10.9.8.7", webapi._RATE_BUCKETS)
            # 修复前：上一步已抛 UnboundLocalError，这里永远执行不到
            self.assertFalse(webapi._rate_limit("10.9.8.7"))
            self.assertEqual(len(webapi._RATE_BUCKETS["10.9.8.7"]), 2)
        finally:
            webapi._RATE_BUCKETS.clear()


class ApiCategoriesHiddenTests(unittest.TestCase):
    """H-02：api_categories 引用了 _tag_counts 的局部名 hidden。"""

    def test_hidden_resolved_when_tags_exist(self):
        from app import webapi

        def fake_tag_counts():
            return [
                {"tag": "hidden-tag", "count": 1},
                {"tag": "ok-tag", "count": 2},
            ]

        saved = (
            webapi._tag_counts,
            webapi._hidden_gallery_tags,
            webapi._public_api_key,
            webapi.LIBRARY_DIR,
        )
        try:
            webapi._tag_counts = fake_tag_counts
            webapi._hidden_gallery_tags = lambda: {"hidden-tag"}
            webapi._public_api_key = lambda: "test-key"
            # 修复前：循环体执行到 it["tag"] in hidden 即 NameError（500）
            with tempfile.TemporaryDirectory() as tmp:
                webapi.LIBRARY_DIR = Path(tmp)
                response = asyncio.run(
                    webapi.api_categories(api_key="test-key", request=None)
                )
            payload = json.loads(response.body)
            names = [c["name"] for c in payload["data"]["categories"]]
            self.assertEqual(names, ["ok-tag"])
        finally:
            (
                webapi._tag_counts,
                webapi._hidden_gallery_tags,
                webapi._public_api_key,
                webapi.LIBRARY_DIR,
            ) = saved


class AdminStatusSnapshotAgeHoursTests(unittest.TestCase):
    """H-03（源级护栏）：age_hours 必须在连接判定分支之外初始化。

    admin_status_snapshot 依赖大量模块级单例，完整行为测试需要重型 mock；
    此处沿用本仓库既有的钉文本护栏风格（docs/review/2026-11-24/ops.md T-05）。
    """

    def test_age_hours_initialized_before_connection_branch(self):
        source = (ROOT / "app" / "main.py").read_text(encoding="utf-8-sig")
        start = source.index("async def admin_status_snapshot")
        rest = source[start:]
        nxt = rest.find("\nasync def ", 1)
        fn = rest if nxt < 0 else rest[:nxt]
        branch = fn.index("if not CLIENT.is_connected()")
        init = fn.index("age_hours = None")
        self.assertLess(
            init,
            branch,
            "age_hours 必须在 TG 掉线分支之前初始化（掉线分支不赋值，"
            "而 merged_health 会读取它）",
        )


def _request(path, method="GET", body=b"", auth=None):
    from starlette.requests import Request

    delivered = False

    async def receive():
        nonlocal delivered
        if delivered:
            return {"type": "http.request", "body": b"", "more_body": False}
        delivered = True
        return {"type": "http.request", "body": body, "more_body": False}

    headers = [(b"host", b"test")]
    if auth is not None:
        headers.append((b"authorization", auth))
    return Request(
        {
            "type": "http",
            "http_version": "1.1",
            "scheme": "http",
            "path": path,
            "raw_path": path.encode(),
            "query_string": b"",
            "method": method,
            "headers": headers,
            "client": ("127.0.0.1", 1234),
            "server": ("test", 80),
        },
        receive,
    )


def _endpoint(router, path, method="GET"):
    for route in router.routes:
        if route.path == path and method in route.methods:
            return route.endpoint
    raise AssertionError(f"route missing: {method} {path}")


async def _call(endpoint, request):
    result = endpoint(request)
    if asyncio.iscoroutine(result):
        result = await result
    return result


class RequireAuthCountingTests(unittest.IsolatedAsyncioTestCase):
    """H-05：登录失败计数的口径。

    - 无凭证访问（页面打开 / 状态轮询 / 过期会话 cookie）不计数；
    - 提供了 Basic 凭证但不匹配（真实爆破尝试）仍然计数；
    - 登录提交密码错误仍然计数。
    """

    class _RecordingServer:
        username = "admin"
        password = "stub-password"
        csrf_token = "token"

        def session_csrf(self, _credential):
            return self.csrf_token


        def __init__(self):
            self.recorded = []

        def _auth_blocked(self, address):
            return False

        def _authorized(self, header):
            return False

        def _clear_auth_failures(self, address):
            while self.recorded:
                self.recorded.pop()

        def _record_auth_failure(self, address):
            self.recorded.append(address)

        def _load_tag_rules(self):
            return []

    async def _make_router(self):
        from app.admin_web import build_admin_router

        server = self._RecordingServer()
        return server, build_admin_router(server)

    async def test_bare_page_requests_do_not_record(self):
        server, router = await self._make_router()
        page = _endpoint(router, "/admin")
        for _ in range(5):
            response = await _call(page, _request("/admin"))
            self.assertEqual(response.status_code, 200)
        # 修复前：5 次无凭证 GET 即把 127.0.0.1 推入锁定窗口
        self.assertEqual(server.recorded, [])

    async def test_wrong_basic_credentials_still_record(self):
        server, router = await self._make_router()
        page = _endpoint(router, "/admin")
        for _ in range(3):
            await _call(page, _request("/admin", auth=b"Basic d3Jvbmc="))
        self.assertEqual(len(server.recorded), 3)

    async def test_login_submit_wrong_password_records(self):
        server, router = await self._make_router()
        submit = _endpoint(router, "/admin/login", "POST")
        response = await _call(
            submit,
            _request(
                "/admin/login",
                method="POST",
                body=b"username=admin&password=wrong",
            ),
        )
        self.assertEqual(response.status_code, 200)  # 登录页错误重渲染
        self.assertEqual(len(server.recorded), 1)


class HealthStaleCacheTests(unittest.TestCase):
    """H-08：_health 只复用 60 秒内的快照；超龄必须重新探测。"""

    def test_fresh_cache_reused_and_stale_cache_reprobes(self):
        from app.admin import AdminServer

        calls = []

        async def health_callback():
            calls.append(1)
            return {"healthy": True, "telegram_connected": True}

        loop = asyncio.new_event_loop()
        thread = threading.Thread(target=loop.run_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                config_path = Path(tmp) / "config.yaml"
                config_path.write_text("channels: []\n", encoding="utf-8")
                server = AdminServer(
                    {},
                    config_path,
                    Path(tmp) / "data",
                    loop,
                    None,
                    None,
                    None,
                    health_callback,
                )
                # 1) 无缓存 → 直接探测
                first = server._health()
                self.assertTrue(first["healthy"])
                self.assertEqual(len(calls), 1)

                # 2) 新鲜缓存 → 复用，不再探测
                server._status_cache["ts"] = time.monotonic()
                server._status_cache["data"] = {"healthy": True, "cached": True}
                second = server._health()
                self.assertTrue(second.get("cached"))
                self.assertEqual(len(calls), 1)

                # 3) 过期缓存（1 小时前）→ 必须重新探测，不得返回冻结快照
                server._status_cache["ts"] = time.monotonic() - 3600.0
                third = server._health()
                self.assertIsNone(third.get("cached"))
                self.assertTrue(third["healthy"])
                self.assertEqual(len(calls), 2)
        finally:
            loop.call_soon_threadsafe(loop.stop)
            thread.join(timeout=2)
            loop.close()


if __name__ == "__main__":
    unittest.main()
