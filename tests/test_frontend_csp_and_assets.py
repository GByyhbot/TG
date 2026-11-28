# -*- coding: utf-8 -*-
"""Phase 2 前端资产外移与全站严格 CSP 的守卫（REFACTOR_AND_GPU_PLAN §4.3.3）。

三件事：
  1. 全站 HTML 输出零内联：<script> 必须带 src、无 on[a-z]+= 事件属性、无 <style> 块；
  2. 页面引用的全部静态资产都带内容 hash 版本，HTTP 路由 200 + immutable 永久缓存；
  3. 公开页（/、/gallery、/tg/login）与控制台登录页的响应头都带 script-src 'self'。

HTTP 行为走真实 uvicorn + urllib（与 test_gallery_http / test_web_service_worker 同口径，
不用 httpx——requirements 没有 pin 它，护栏必须在候选镜像里也跑得起来）。
"""
import os
import re
import secrets
import socket
import threading
import time
import unittest
import urllib.error
import urllib.request

from app import static_rev
from app.gallery_html import GALLERY_HTML
from app.index_html import INDEX_HTML
from app.login_html import LOGIN_HTML as TG_LOGIN_HTML

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC_DIR = os.path.join(ROOT, "app", "static")
PASSWORD = "csp-guard-password"


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def page_sources():
    """全站六个 HTML 输出：四个 .py 模板（导入时已做版本化重写）+ 两个静态页（服务时重写）。"""
    from app.admin_web import LOGIN_HTML as ADMIN_LOGIN_HTML
    similar = static_rev.apply(read(os.path.join(STATIC_DIR, "similar.html")))
    trash = static_rev.apply(read(os.path.join(STATIC_DIR, "trash.html")))
    return [
        ("图库", GALLERY_HTML),
        ("门户", INDEX_HTML),
        ("TG 登录", TG_LOGIN_HTML),
        ("控制台登录", ADMIN_LOGIN_HTML),
        ("相似审核", similar),
        ("回收站", trash),
    ]


class NoInlineCodeTests(unittest.TestCase):
    """CSP script-src 'self' 的结构性前提：页面输出里没有任何可被执行的内联代码。"""

    INLINE_SCRIPT_RE = re.compile(r"<script(?![^>]*\bsrc=)[^>]*>", re.I)
    INLINE_EVENT_RE = re.compile(r"\son[a-z]+\s*=", re.I)

    def test_no_bare_script_tag_anywhere(self):
        for name, html in page_sources():
            self.assertIsNone(self.INLINE_SCRIPT_RE.search(html),
                              f"{name} 仍有内联 <script>（CSP script-src 'self' 下不执行）")

    def test_no_inline_event_handler_anywhere(self):
        for name, html in page_sources():
            self.assertIsNone(self.INLINE_EVENT_RE.search(html),
                              f"{name} 仍有内联事件属性 on*=（CSP 下不执行，应走事件委托）")

    def test_no_style_block_anywhere(self):
        for name, html in page_sources():
            self.assertNotIn("<style", html.lower(), f"{name} 仍有页内 <style> 块")

    def test_scanner_is_not_vacuous(self):
        self.assertIsNotNone(self.INLINE_SCRIPT_RE.search("<script>bad()</script>"))
        self.assertIsNone(self.INLINE_SCRIPT_RE.search('<script src="/x.js"></script>'))
        self.assertIsNotNone(self.INLINE_EVENT_RE.search('<button onclick="x()">'))
        self.assertIsNone(self.INLINE_EVENT_RE.search('<button data-gallery-action="close">'))


class VersionedAssetTests(unittest.TestCase):
    """页面引用的每个静态资产都必须带 8 位内容 hash（immutable 缓存的失效机制）。"""

    ASSET_URL_RE = re.compile(r'(?P<q>["\'])/(?P<name>[A-Za-z0-9._-]+\.(?:css|js))(?P<ver>\?v=[0-9a-f]{8})?(?P=q)')

    def test_every_asset_reference_is_hash_versioned(self):
        for name, html in page_sources():
            for match in self.ASSET_URL_RE.finditer(html):
                asset = match.group("name")
                self.assertIsNotNone(match.group("ver"),
                                     f"{name} 引用 /{asset} 缺 ?v= 内容 hash")
                self.assertIn(asset, static_rev._ASSETS, f"/{asset} 未纳入 static_rev 版本化名单")

    def test_sw_js_is_the_deliberate_exception(self):
        """sw.js 固定 URL（不能内容 hash），靠 no-cache 校验；注册调用在 gallery.js 里。"""
        for name, html in page_sources():
            self.assertNotIn('"/sw.js?v=', html, f"{name} 给 sw.js 加了版本参数（会破坏注册）")
            self.assertNotIn('"/sw.js"', html, f"{name} 直接引用了 sw.js（注册在 gallery.js）")


class StaticRouteTests(unittest.TestCase):
    """每个版本化资产的路由都返回 200 + immutable（真实 HTTP 往返）。"""

    @classmethod
    def setUpClass(cls):
        import uvicorn
        from app.webapi import web_app
        cls.sock = socket.socket()
        cls.sock.bind(("127.0.0.1", 0))
        cls.base = f"http://127.0.0.1:{cls.sock.getsockname()[1]}"
        cls.server = uvicorn.Server(uvicorn.Config(web_app, log_level="error", lifespan="off"))
        cls.thread = threading.Thread(target=cls.server.run,
                                      kwargs={"sockets": [cls.sock]}, daemon=True)
        cls.thread.start()
        deadline = time.monotonic() + 10
        while not cls.server.started:
            if time.monotonic() > deadline:
                raise RuntimeError("uvicorn 测试服务 10 秒内未就绪")
            time.sleep(.01)

    @classmethod
    def tearDownClass(cls):
        cls.server.should_exit = True
        cls.thread.join(timeout=5)
        cls.sock.close()

    def _get(self, path):
        req = urllib.request.Request(self.base + path, headers={"Accept-Encoding": "identity"})
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, {k.lower(): v for k, v in resp.headers.items()}
        except urllib.error.HTTPError as exc:
            return exc.code, {k.lower(): v for k, v in exc.headers.items()}

    def test_every_versioned_asset_serves_immutable(self):
        for asset in static_rev._ASSETS:
            status, headers = self._get(f"/{asset}?v={static_rev.rev(asset)}")
            self.assertEqual(200, status, f"/{asset} 路由缺失或非 200")
            self.assertIn("immutable", headers.get("cache-control", ""),
                          f"/{asset} 缺 immutable 缓存头")

    def test_new_phase2_assets_are_reachable(self):
        for asset in ("gallery.css", "gallery.js", "portal.css", "portal.js",
                      "auth.css", "tg-login.js", "review.css"):
            self.assertIn(asset, static_rev._ASSETS, f"/{asset} 未纳入版本化名单")
            status, _ = self._get(f"/{asset}?v={static_rev.rev(asset)}")
            self.assertEqual(200, status)


class PublicPageCspTests(unittest.TestCase):
    """公开页三路由的安全响应头（此前裸 HTMLResponse 无任何头）。"""

    @classmethod
    def setUpClass(cls):
        import uvicorn
        from app.webapi import web_app
        cls.sock = socket.socket()
        cls.sock.bind(("127.0.0.1", 0))
        cls.base = f"http://127.0.0.1:{cls.sock.getsockname()[1]}"
        cls.server = uvicorn.Server(uvicorn.Config(web_app, log_level="error", lifespan="off"))
        cls.thread = threading.Thread(target=cls.server.run,
                                      kwargs={"sockets": [cls.sock]}, daemon=True)
        cls.thread.start()
        deadline = time.monotonic() + 10
        while not cls.server.started:
            if time.monotonic() > deadline:
                raise RuntimeError("uvicorn 测试服务 10 秒内未就绪")
            time.sleep(.01)

    @classmethod
    def tearDownClass(cls):
        cls.server.should_exit = True
        cls.thread.join(timeout=5)
        cls.sock.close()

    def _headers(self, path):
        req = urllib.request.Request(self.base + path, headers={"Accept-Encoding": "identity"})
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, {k.lower(): v for k, v in resp.headers.items()}
        except urllib.error.HTTPError as exc:
            return exc.code, {k.lower(): v for k, v in exc.headers.items()}

    def test_public_pages_carry_strict_csp(self):
        for path in ("/", "/gallery", "/tg/login"):
            status, headers = self._headers(path)
            self.assertEqual(200, status, path)
            csp = headers.get("content-security-policy", "")
            self.assertIn("script-src 'self'", csp, f"{path} 缺 script-src 'self'")
            self.assertNotIn("script-src 'self' 'unsafe-inline'", csp, path)
            self.assertIn("frame-ancestors 'none'", csp, path)
            self.assertEqual("nosniff", headers.get("x-content-type-options", ""), path)
            self.assertEqual("DENY", headers.get("x-frame-options", ""), path)


class ConsoleLoginCspTests(unittest.TestCase):
    """控制台登录页（admin 路由）同样 script-src 'self'——直调端点验证 _secured 生效。"""

    class Stub:
        from app.admin import AdminServer as _AdminServer

        username = "admin"
        password = PASSWORD
        session_csrf = _AdminServer.session_csrf

        def __init__(self):
            self.csrf_seed = secrets.token_urlsafe(32)

        def _auth_blocked(self, _address):
            return False

        def _authorized(self, header):
            return bool(header)

        def _clear_auth_failures(self, _address):
            pass

        def _record_auth_failure(self, _address):
            pass

    def test_admin_login_page_has_script_src_self(self):
        patcher = None
        try:
            from unittest.mock import patch as _patch
            patcher = _patch.dict(os.environ, {"TG_ADMIN_PASSWORD": PASSWORD})
            patcher.start()
            from app.admin_web import build_admin_router
            router = build_admin_router(self.Stub())
            endpoint = next(r.endpoint for r in router.routes
                            if getattr(r, "path", "") == "/admin/login" and "GET" in r.methods)
            from starlette.requests import Request

            async def _receive():
                return {"type": "http.request", "body": b"", "more_body": False}

            request = Request({
                "type": "http", "http_version": "1.1", "method": "GET", "path": "/admin/login",
                "raw_path": b"/admin/login", "root_path": "", "scheme": "http",
                "query_string": b"",
                "headers": [("host", b"testserver")],
                "server": ("testserver", 80), "client": ("127.0.0.1", 4321),
            }, _receive)
            import asyncio
            response = endpoint(request)
            if asyncio.iscoroutine(response):
                response = asyncio.run(response)
            self.assertEqual(200, response.status_code)
            self.assertIn("script-src 'self'",
                          response.headers.get("content-security-policy", ""))
        finally:
            if patcher is not None:
                patcher.stop()


if __name__ == "__main__":
    unittest.main()
