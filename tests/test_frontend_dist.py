# -*- coding: utf-8 -*-
"""前端构建产物守卫（批次 0 底座 + 批次 1 门户/图库）。

`frontend/scripts/check-dist.mjs` 在 `npm run build` 末尾扫一遍产物；这里是同一套口径的
Python 镜像，额外补上「产物经后端路由真实提供」的那一半（HTTP 往返走 uvicorn 线程 +
urllib，不用 httpx——requirements 没有 pin 它，护栏必须在候选镜像里也跑得起来）。

**产物缺失必须红，不许静默跳过**：公开页的 HTML 现在来自 dist，缺产物就是线上 503，
跳过等于把「没构建」伪装成「通过」。
"""
import os
import re
import socket
import threading
import time
import unittest
import urllib.error
import urllib.request

from app.webapi import FRONTEND_DIST_DIR, web_app

PAGES = ("portal.html", "gallery.html")
ROUTES = (("/", "portal.html"), ("/gallery", "gallery.html"))

INLINE_SCRIPT_RE = re.compile(r"<script(?![^>]*\bsrc=)[^>]*>", re.I)
INLINE_EVENT_RE = re.compile(r"\son[a-z]+\s*=", re.I)
STYLE_BLOCK_RE = re.compile(r"<style", re.I)
INLINE_STYLE_ATTR_RE = re.compile(r"\sstyle\s*=\s*[\"']", re.I)
DATA_URI_RE = re.compile(r"(?:src|href)\s*=\s*[\"']data:", re.I)
ASSET_REF_RE = re.compile(r"(?:src|href)\s*=\s*[\"'](/[^\"']+)[\"']")
STYLESHEET_RE = re.compile(r"<link[^>]+rel=[\"']stylesheet[\"'][^>]*>", re.I)
HASHED_RE = re.compile(
    r"^/assets/[A-Za-z0-9._-]+-[A-Za-z0-9_-]{6,}\.(?:js|css|svg|png|webp|woff2)$")


def read_dist(name):
    with open(os.path.join(FRONTEND_DIST_DIR, name), encoding="utf-8") as fh:
        return fh.read()


def setUpModule():
    """产物目录必须存在（no silent skip）。"""
    if not os.path.isdir(FRONTEND_DIST_DIR):
        raise AssertionError(
            "找不到前端产物目录 %s：先在 frontend/ 执行 `npm ci && npm run build`"
            "（或用 TG_FRONTEND_DIST 指向镜像里的 /app/dist）" % FRONTEND_DIST_DIR)


class DistTreeTests(unittest.TestCase):
    """多入口构建必须同时产出两个公开页 + 一份 JS 与一份 CSS。"""

    def test_both_public_pages_are_built(self):
        missing = [name for name in PAGES
                   if not os.path.isfile(os.path.join(FRONTEND_DIST_DIR, name))]
        self.assertEqual([], missing, "产物缺公开页 HTML：%s" % missing)

    def test_assets_dir_has_js_and_css(self):
        assets = os.listdir(os.path.join(FRONTEND_DIST_DIR, "assets"))
        self.assertTrue([n for n in assets if n.endswith(".js")], "assets/ 里没有 JS 产物")
        self.assertTrue([n for n in assets if n.endswith(".css")], "assets/ 里没有 CSS 产物")


class DistCspScanTests(unittest.TestCase):
    """CSP：公开页 script-src 'self' / style-src 无 unsafe-inline，管理台还禁 data:。"""

    def test_no_inline_script_event_style_or_data_uri(self):
        problems = []
        for page in PAGES:
            html = read_dist(page)
            if INLINE_SCRIPT_RE.search(html):
                problems.append("%s 出现无 src 的 <script>（CSP 下不执行，页面白屏）" % page)
            if INLINE_EVENT_RE.search(html):
                problems.append("%s 出现 on*= 内联事件属性" % page)
            if STYLE_BLOCK_RE.search(html):
                problems.append("%s 出现 <style> 块" % page)
            if INLINE_STYLE_ATTR_RE.search(html):
                problems.append("%s 出现 style= 内联样式" % page)
            if DATA_URI_RE.search(html):
                problems.append("%s 引用了 data: 资源" % page)
        self.assertEqual([], problems, "产物不合规：\n" + "\n".join(problems))

    def test_asset_references_are_hashed_and_exist(self):
        problems = []
        for page in PAGES:
            for ref in ASSET_REF_RE.findall(read_dist(page)):
                if not ref.startswith("/assets/"):
                    continue
                if not HASHED_RE.match(ref):
                    problems.append("%s 引用的 %s 文件名缺内容 hash" % (page, ref))
                if not os.path.isfile(os.path.join(FRONTEND_DIST_DIR, ref.lstrip("/"))):
                    problems.append("%s 引用的 %s 在产物里不存在" % (page, ref))
        self.assertEqual([], problems, "资源引用不合规：\n" + "\n".join(problems))

    def test_ui_theme_precedes_every_stylesheet(self):
        """主题唯一来源：/ui-theme.js 必须排在所有样式表之前，否则首帧闪深色。"""
        for page in PAGES:
            html = read_dist(page)
            theme_at = html.index("/ui-theme.js") if "/ui-theme.js" in html else -1
            self.assertNotEqual(-1, theme_at, "%s 没有引入 /ui-theme.js" % page)
            for match in STYLESHEET_RE.finditer(html):
                self.assertLess(theme_at, match.start(),
                                "%s 的样式表排在 /ui-theme.js 之前" % page)

    def test_scanner_is_not_vacuous(self):
        self.assertIsNotNone(INLINE_SCRIPT_RE.search("<script>bad()</script>"))
        self.assertIsNone(INLINE_SCRIPT_RE.search('<script src="/x.js"></script>'))
        self.assertIsNotNone(INLINE_EVENT_RE.search('<button onclick="x()">'))
        self.assertIsNone(INLINE_EVENT_RE.search('<button data-gallery-action="close">'))
        self.assertIsNotNone(STYLE_BLOCK_RE.search("<style>p{}</style>"))
        self.assertIsNotNone(INLINE_STYLE_ATTR_RE.search('<p style="color:red">'))
        self.assertIsNotNone(DATA_URI_RE.search('<img src="data:image/png;base64,AA">'))
        self.assertIsNone(HASHED_RE.match("/assets/portal.js"))
        self.assertIsNotNone(HASHED_RE.match("/assets/portal-BkdXKKd-.js"))


class DistRouteTests(unittest.TestCase):
    """产物经后端路由真实提供：HTML 带严格 CSP，/assets/* 带 immutable，缺失真 404。"""

    @classmethod
    def setUpClass(cls):
        import uvicorn
        cls.sock = socket.socket()
        cls.sock.bind(("127.0.0.1", 0))
        cls.base = "http://127.0.0.1:%d" % cls.sock.getsockname()[1]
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
        req = urllib.request.Request(self.base + path,
                                     headers={"Accept-Encoding": "identity"})
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()
        except urllib.error.HTTPError as exc:
            return exc.code, {k.lower(): v for k, v in exc.headers.items()}, exc.read()

    def test_public_pages_serve_the_built_html_with_strict_csp(self):
        for path, name in ROUTES:
            status, headers, body = self._get(path)
            self.assertEqual(200, status, path)
            self.assertEqual(read_dist(name), body.decode("utf-8"),
                             "%s 返回的不是 dist/%s 的内容" % (path, name))
            csp = headers.get("content-security-policy", "")
            self.assertIn("script-src 'self'", csp, "%s 缺 script-src 'self'" % path)
            # 只对 script-src 收紧：style-src 的 'unsafe-inline' 是 _PUBLIC_PAGE_HEADERS 的
            # 既有口径（服务端渲染的 /tg/login 仍需要），本批不动它。
            directive = csp.split("script-src", 1)[1].split(";", 1)[0]
            self.assertNotIn("unsafe-inline", directive, path)

    def test_hashed_assets_serve_immutable(self):
        for name in sorted(os.listdir(os.path.join(FRONTEND_DIST_DIR, "assets"))):
            status, headers, body = self._get("/assets/" + name)
            self.assertEqual(200, status, "/assets/%s" % name)
            self.assertIn("immutable", headers.get("cache-control", ""),
                          "/assets/%s 缺 immutable（文件名已带内容 hash）" % name)
            self.assertTrue(body, "/assets/%s 返回了空 body" % name)

    def test_missing_asset_is_a_real_404(self):
        """_serve_static 的「200 + 空 body」在产物路由上必须不存在：否则空 JS 会被缓存一年。"""
        paths = ("/assets/nope-deadbeef.js", "/assets/../portal.html",
                 "/assets/..%2f..%2fapp%2fwebapi.py")
        for path in paths:
            status, _, body = self._get(path)
            self.assertEqual(404, status, path)
            self.assertFalse(body and status == 200, path)

    def test_ui_theme_is_served_from_app_static_not_from_dist(self):
        """主题脚本不进 Vite 产物（唯一来源是 app/static/ui-theme.js + static_rev 版本化）。"""
        self.assertFalse(os.path.isfile(os.path.join(FRONTEND_DIST_DIR, "ui-theme.js")))
        status, headers, body = self._get("/ui-theme.js")
        self.assertEqual(200, status)
        self.assertIn(b"theme-toggle", body)


if __name__ == "__main__":
    unittest.main()
