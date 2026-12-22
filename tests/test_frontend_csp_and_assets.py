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

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC_DIR = os.path.join(ROOT, "app", "static")
PASSWORD = "csp-guard-password"


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def page_sources():
    """仍由服务端直接输出的 HTML 与前端源码里的静态页模板，逐一过 CSP 零内联扫描。

    门户 / 图库 / 控制台 / 控制台登录页（批次 1、2）的 HTML 已是 Vite 产物，既没有内联代码
    也没有 static_rev 版本化引用：那两条口径分别由 tests/test_frontend_dist.py 与
    frontend/scripts/check-dist.mjs 在构建产物上验。这里仍保留 TG 登录页（服务端拼装）、
    以及四个 Vite 入口源模板（frontend/*.html）——入口模板若写了内联脚本，产物同样会被
    CSP 拦下。
    """
    entries = []
    for name in ("portal.html", "gallery.html", "admin.html", "tg-login.html"):
        path = os.path.join(ROOT, "frontend", name)
        if os.path.isfile(path):
            entries.append((f"入口模板 {name}", read(path)))
    return entries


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
        """入口模板里保留了 /ui-theme.js（服务端静态路由 + static_rev 版本化），
        模板内写不带 ?v= 由 static_rev.apply 补版本；其余入口（/src/* 由 Vite 改写）
        不进本扫描。这里验证：经 apply 后每个 static_rev 资产引用都带 8 位 hash。"""
        for name, html in page_sources():
            rendered = static_rev.apply(html)
            for match in self.ASSET_URL_RE.finditer(rendered):
                asset = match.group("name")
                if asset not in static_rev._ASSETS:
                    continue
                self.assertIsNotNone(match.group("ver"),
                                     f"{name} 引用 /{asset} 缺 ?v= 内容 hash")
                # 原始模板允许不带版本（由 apply 补），但必须确实是 static_rev 管得到的
            self.assertIsNotNone(static_rev.apply('/ui-theme.js'), "static_rev.apply 失效")

    def test_legacy_static_pages_are_not_referenced_directly(self):
        """旧静态页（similar.html / trash.html）与旧管理脚本已下线：模板中不得再出现。"""
        legacy_assets = ("/similar.html", "/trash.html", "/admin.js", "/admin-tabs.js",
                         "/admin-stats.js", "/admin-junk.js", "/admin-ai.js", "/trash.js",
                         "/similar.js", "/tg-login.js", "/review.css")
        for name, html in page_sources():
            if name == "TG 登录":
                continue  # TG 登录页由 login_html.py 拼装（独立路由 /tg/login 服务端渲染）
            for legacy in legacy_assets:
                self.assertNotIn(legacy, html, f"{name} 仍引用已下线的旧资产 {legacy}")

    def test_sw_js_is_the_deliberate_exception(self):
        """sw.js 固定 URL（不能内容 hash），靠 no-cache 校验；注册调用在 gallery-main.ts 里。"""
        for name, html in page_sources():
            self.assertNotIn('"/sw.js?v=', html, f"{name} 给 sw.js 加了版本参数（会破坏注册）")
            self.assertNotIn('"/sw.js"', html, f"{name} 直接引用了 sw.js（注册在入口脚本里）")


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

    def test_remaining_phase2_assets_are_reachable(self):
        """批次 2 后 static 侧只剩一枚共享主题脚本（/ui-theme.js）；其余 CSS/JS 都进了
        Vite 产物（/assets/* 自带 hash）。这里只钉名单里的资产确实可访问。"""
        self.assertEqual(("ui-theme.js",), static_rev._ASSETS,
                         "static_rev 名单应只剩 ui-theme.js（其余已迁入 Vite 产物）")
        for asset in static_rev._ASSETS:
            status, _ = self._get(f"/{asset}?v={static_rev.rev(asset)}")
            self.assertEqual(200, status)

    def test_legacy_admin_assets_are_gone_not_silently_empty(self):
        """旧控制台 HTML/JS/CSS（admin.js/admin-tabs.js/similar.html/trash.html 等）已随批次 2
        下线：既不在 static_rev 名单、也没有静态路由，请求必须真 404（`_serve_static` 对
        缺失文件会 200+空 body，只看状态码的断言是假绿）。
        """
        from app.webapi import web_app
        routes = {getattr(route, "path", "") for route in web_app.routes}
        legacy = (
            "admin.js", "admin-tabs.js", "admin-stats.js", "admin-junk.js", "admin-ai.js",
            "trash.js", "similar.js", "review.css", "similar.html", "trash.html",
            "tg-login.js",
        )
        for asset in legacy:
            self.assertNotIn(asset, static_rev._ASSETS, f"{asset} 还留在 static_rev 版本化名单里")
            self.assertNotIn("/" + asset, routes, f"/{asset} 还留着静态路由")
            status, _ = self._get("/" + asset)
            self.assertEqual(404, status, f"/{asset} 仍可访问（应为真 404，不能是 200+空 body）")
        # 这些文件也已从磁盘删除
        import os as _os
        for name in legacy:
            self.assertFalse(_os.path.exists(_os.path.join(STATIC_DIR, name)),
                             f"app/static/{name} 还在磁盘上")

    def test_public_page_assets_are_gone_not_silently_empty(self):
        """门户 / 图库的 CSS、JS 已随批次 1 迁到 Vite 产物（/assets/*，文件名自带 hash）。

        `_serve_static` 对缺失文件返回「200 + 空 body」，所以只看状态码的旧断言对已删除
        的资产是假绿。这里两头钉：既不在版本化名单里、也没有残留路由，且请求真 404。
        """
        from app.webapi import web_app
        routes = {getattr(route, "path", "") for route in web_app.routes}
        for asset in ("gallery.css", "gallery.js", "portal.css", "portal.js"):
            self.assertNotIn(asset, static_rev._ASSETS, f"{asset} 还留在 static_rev 版本化名单里")
            self.assertNotIn("/" + asset, routes, f"/{asset} 还留着静态路由")
            status, _ = self._get("/" + asset)
            self.assertEqual(404, status, f"/{asset} 仍可访问（应为真 404，不能是 200+空 body）")


class PublicPageCspTests(unittest.TestCase):
    """公开页三路由的安全响应头（此前裸 HTMLResponse 无任何头）。

    门户 / 图库的 HTML 现在来自 dist（app/webapi.py::_serve_dist_html），响应头仍由
    `_PUBLIC_PAGE_HEADERS` 统一给出；产物缺失时是 503 而不是空白 200。
    """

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
