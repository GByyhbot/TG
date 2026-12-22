# -*- coding: utf-8 -*-
"""批次 4 · L18/L20 Service Worker 护栏测试。

frontend.md L18 说「SW 无 fetch 事件，PWA 名存实亡」，建议删除注册或补离线壳。
决策是**保留、但不做离线壳**：这里曾挂过 cache-first 的 SW，用户机器上可能还留着
`tg-gallery*` 缓存，activate 的清理就是它存在的意义；而图库图片受登录态保护，
任何缓存策略都可能把 A 的图留给 B，所以刻意不写 fetch 监听（等价于全部走网络）。

L20 说脚本以 base64 内嵌在 `app/webapi.py:737`，改一个字都得先解码才能 review。
现已搬到 `app/static/sw.js`，本模块钉住：

1. 源码里不再有 base64 常量，路由直读文件且字节与磁盘一致；
2. 缓存语义仍是 no-cache + `Service-Worker-Allowed: /`（内容 hash 版本化对
   固定注册 URL 不适用，这里不能改成 immutable）；
3. 「没有 fetch 监听」+「清理 tg-gallery 前缀」这两条设计约束不被顺手加回来；
4. 注册用的 `/sw.js` 与路由路径同源。
"""
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SW_JS = os.path.join(ROOT, "app", "static", "sw.js")
WEBAPI_PY = os.path.join(ROOT, "app", "webapi.py")
# 图库已 Vue 化（批次 1）：注册调用在 frontend/src/gallery-main.ts
GALLERY_MAIN = os.path.join(ROOT, "frontend", "src", "gallery-main.ts")

from app.webapi import web_app  # noqa: E402


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


class ServiceWorkerFileTests(unittest.TestCase):
    def test_script_lives_in_static_dir(self):
        self.assertTrue(os.path.isfile(SW_JS), "app/static/sw.js 不存在")
        self.assertGreater(len(read(SW_JS)), 200, "SW 脚本被清空")

    def test_no_base64_left_in_webapi(self):
        src = read(WEBAPI_PY)
        self.assertNotIn("PWA_SW_B64", src)
        self.assertNotIn("b64decode", src)
        self.assertRegex(src, r'open\(os\.path\.join\(ADMIN_STATIC_DIR,\s*"sw\.js"\)')

    def test_parseable_by_node(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("环境里没有 node")
        proc = subprocess.run([node, "--check", SW_JS], capture_output=True, text=True)
        self.assertEqual(0, proc.returncode, proc.stderr[-400:])


class ServiceWorkerDesignTests(unittest.TestCase):
    """L18 决策的两条硬约束。"""

    def setUp(self):
        self.js = read(SW_JS)

    def test_no_fetch_handler_by_design(self):
        self.assertIsNone(
            re.search(r"""addEventListener\(\s*['"]fetch['"]""", self.js),
            "加了 fetch 监听就等于开始缓存受登录态保护的图片（L18 决策）")

    def test_still_purges_legacy_caches(self):
        self.assertIn("addEventListener('install'", self.js)
        self.assertIn("skipWaiting()", self.js)
        self.assertIn("addEventListener('activate'", self.js)
        self.assertRegex(self.js, r"startsWith\('tg-gallery'\)")
        self.assertIn("caches.delete", self.js)
        self.assertIn("clients.claim()", self.js)

    def test_scanner_is_not_vacuous(self):
        self.assertTrue(re.search(r"""addEventListener\(\s*['"]fetch['"]""",
                                  "self.addEventListener('fetch', h)"))


class ServiceWorkerRouteTests(unittest.TestCase):
    """路由行为走真实 uvicorn + urllib，与 `test_gallery_http.py` 同一口径。

    不用 `httpx.ASGITransport`：requirements 没有 pin httpx，护栏必须在候选镜像里也跑得起来。
    """

    @classmethod
    def setUpClass(cls):
        import uvicorn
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
                return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()
        except urllib.error.HTTPError as exc:
            return exc.code, {k.lower(): v for k, v in exc.headers.items()}, exc.read()

    def test_route_serves_the_file_verbatim(self):
        status, headers, body = self._get("/sw.js")
        self.assertEqual(200, status)
        with open(SW_JS, "rb") as fh:
            self.assertEqual(fh.read(), body)
        self.assertIn("application/javascript", headers.get("content-type", ""))

    def test_cache_headers_stay_revalidating(self):
        _status, headers, _body = self._get("/sw.js")
        self.assertEqual("no-cache", headers.get("cache-control"))
        self.assertEqual("/", headers.get("service-worker-allowed"))
        self.assertNotIn("immutable", headers.get("cache-control", ""))

    def test_registration_matches_route(self):
        registered = re.findall(r"""navigator\.serviceWorker\.register\(\s*['"]([^'"]+)""",
                                read(GALLERY_MAIN))
        self.assertEqual(["/sw.js"], registered)
        paths = {getattr(r, "path", None) for r in web_app.routes}
        self.assertIn("/sw.js", paths)


if __name__ == "__main__":
    unittest.main()
