# -*- coding: utf-8 -*-
"""L14 重做（批次 7 第 6 项）：自写白名单压缩中间件的行为守卫。

两层。第一层是纯 ASGI 单元层（`asyncio.run` + 假下游），只有它能精确造出真实路由
不好凑的形状：`Content-Encoding` 已存在、206 `Content-Range`、204/304 无响应体、
多块流式、超过 `MAX_BUFFER` 的大响应、白名单内但压完反而变大的内容。
第二层是真实 HTTP（uvicorn 线程 + urllib，口径同 tests/test_webapi_public_http.py），
钉的是这条改动的原始契约：**文本走 gzip、`image/jpeg` 一个字节都不动**。
批次 4 撤回 L14 就是因为判定挂在 Starlette 的内部排除表上（§16），所以这里的断言
全部打在自己的代码与真实字节上，不引用 `DEFAULT_EXCLUDED_CONTENT_TYPES`。

口径限制（诚实记录）：本机 uvicorn + urllib 已经覆盖白名单本身，但「镜像内同一结论」
仍要在候选镜像里复跑一次——`tests/` 会整目录上传，发布门禁会带上本文件，
`image/jpeg` 无 `content-encoding` 的断言在镜像里同样成立才算闭环。
"""
import asyncio
import gzip
import json
import os
import socket
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from unittest.mock import patch

import uvicorn

from app import http_compress
from app import webapi

JPEG_MAGIC = b'\xff\xd8\xff'
KEY = 'compress-stack-key'


def hscope(path='/', method='GET', accept='gzip'):
    headers = [(b'host', b'testserver'), (b'accept-encoding', accept.encode('latin-1'))] \
        if accept is not None else [(b'host', b'testserver')]
    return {'type': 'http', 'http_version': '1.1', 'method': method, 'path': path,
            'raw_path': path.encode('latin-1'), 'query_string': b'', 'root_path': '',
            'headers': headers, 'client': ('127.0.0.1', 1234), 'server': ('testserver', 80),
            'scheme': 'http'}


async def _drive(middleware, scope, status, headers, chunks):
    """把假下游发出的 ASGI 消息收集成 (status, headers, [（body, more_body）])。"""
    sent = []

    async def send(message):
        sent.append(message)

    async def receive():
        return {'type': 'http.request', 'body': b'', 'more_body': False}

    async def downstream(scope, receive, send):
        await send({'type': 'http.response.start', 'status': status,
                    'headers': [(k.lower().encode('latin-1'), v.encode('latin-1'))
                                for k, v in headers]})
        for index, chunk in enumerate(chunks):
            more = index < len(chunks) - 1
            await send({'type': 'http.response.body', 'body': chunk, 'more_body': more})

    await middleware(downstream).__call__(scope, receive, send)
    start = [m for m in sent if m['type'] == 'http.response.start']
    bodies = [m for m in sent if m['type'] == 'http.response.body']
    return (start[0] if start else None), bodies, sent


def run(middleware, scope, status=200, headers=None, chunks=None):
    headers = headers if headers is not None else [('content-type', 'text/html; charset=utf-8')]
    chunks = chunks if chunks is not None else [b'x' * 4096]
    return asyncio.run(_drive(middleware, scope, status, headers, chunks))


def header_map(start):
    return {} if start is None else {k.decode('latin-1').lower(): v.decode('latin-1')
                                     for k, v in start['headers']}


def joined(bodies):
    return b''.join(m.get('body') or b'' for m in bodies)


class WhitelistTests(unittest.TestCase):
    """白名单必须是自己维护的名单，不是 Starlette 的内部表。"""

    def test_text_and_json_types_are_compressible(self):
        for value in ('text/html', 'text/css; charset=utf-8', 'application/json',
                      'application/javascript; charset=utf-8', 'text/javascript',
                      'text/csv; charset=utf-8', 'application/manifest+json',
                      'application/xml', 'image/svg+xml'):
            self.assertTrue(http_compress.is_compressible(value), value)

    def test_binary_and_stream_types_are_left_alone(self):
        for value in ('image/jpeg', 'image/webp', 'image/png', 'video/mp4',
                      'application/octet-stream', 'font/woff2', 'image/svg',
                      'text/event-stream', '', None, 'TEXT/EVENT-STREAM'):
            self.assertFalse(http_compress.is_compressible(value), value)

    def test_accept_encoding_parsing_covers_q_zero_and_wildcard(self):
        cases = [('gzip', True), ('GZIP', True), ('br;q=1.0, gzip;q=0.8', True),
                 ('gzip;q=0', False), ('*', True), ('gzip;q=0.0, br', False),
                 ('identity;q=1, *;q=0', False), ('deflate, gzip', True),
                 ('x-gzip', False), ('', False), (None, False), ('gzip;q=bogus', True)]
        for value, expected in cases:
            self.assertEqual(expected, http_compress.wants_gzip(value), repr(value))

    def test_middleware_skips_clients_that_do_not_accept_gzip(self):
        start, bodies, _ = run(http_compress.TextCompressionMiddleware,
                               hscope(accept='identity'), chunks=[b'a' * 4096])
        self.assertNotIn('content-encoding', header_map(start))
        self.assertEqual(b'a' * 4096, joined(bodies))


class PassthroughTests(unittest.TestCase):
    """不合格的回答必须原样透传——这正是批次 4 撤回时要防的那件事。"""

    def test_image_response_is_forwarded_without_a_single_copy(self):
        middleware = http_compress.TextCompressionMiddleware
        start_message = {'type': 'http.response.start', 'status': 200,
                         'headers': [(b'content-type', b'image/jpeg'),
                                     (b'content-length', b'204800')]}
        body_message = {'type': 'http.response.body', 'body': JPEG_MAGIC + b'z' * 3000,
                        'more_body': False}
        seen = []

        async def downstream(scope, receive, send):
            await send(start_message)
            await send(body_message)

        async def capture(message):
            seen.append(message)

        async def receive():
            return {'type': 'http.request', 'body': b'', 'more_body': False}

        async def go():
            await middleware(downstream)(hscope(), receive, capture)

        asyncio.run(go())
        self.assertEqual([start_message, body_message], seen,
                         '图片回答被重建过：白名单没有真的挡住二进制内容')
        self.assertTrue(all(m is not None for m in seen))
        self.assertIs(start_message, seen[0])
        self.assertIs(body_message, seen[1])

    def test_already_encoded_and_partial_responses_are_not_touched(self):
        start, bodies, _ = run(http_compress.TextCompressionMiddleware, hscope(),
                               headers=[('content-type', 'text/css'),
                                        ('content-encoding', 'br')], chunks=[b'a' * 4096])
        self.assertEqual('br', header_map(start).get('content-encoding'),
                         '已编码的响应被二次 gzip，客户端解出来是垃圾')
        self.assertEqual(b'a' * 4096, joined(bodies))

        start, bodies, _ = run(http_compress.TextCompressionMiddleware, hscope(), status=206,
                               headers=[('content-type', 'text/html'),
                                        ('content-range', 'bytes 0-4095/9000')],
                               chunks=[b'a' * 4096])
        self.assertNotIn('content-encoding', header_map(start), '分段响应被改写，Range 语义会失效')
        self.assertEqual(b'a' * 4096, joined(bodies))

    def test_no_body_statuses_pass_through(self):
        for status in (204, 304):
            start, bodies, _ = run(http_compress.TextCompressionMiddleware, hscope(),
                                   status=status,
                                   headers=[('content-type', 'text/html')], chunks=[])
            self.assertEqual([], bodies, 'status=%d 不该被造出响应体' % status)
            self.assertNotIn('content-encoding', header_map(start))

    def test_head_style_empty_body_keeps_declared_length(self):
        # HEAD 走的是单元层而不是 HTTP 层：这些路由是 FastAPI `@app.get`，实测 HEAD 直接 405
        # （Starlette 的 `Route` 会自动带上 HEAD，FastAPI 的 `APIRoute` 不会）。
        # 这里钉的是「空响应体 + 声明了长度」这一种消息形状：不得被改写成 gzip、
        # 也不得把 content-length 抹成 0，否则 HEAD 探到的大小就错了。
        start, bodies, _ = run(http_compress.TextCompressionMiddleware, hscope(method='HEAD'),
                               headers=[('content-type', 'text/css; charset=utf-8'),
                                        ('content-length', '64237')], chunks=[b''])
        got = header_map(start)
        self.assertNotIn('content-encoding', got, '空响应体也被标了 gzip')
        self.assertEqual('64237', got.get('content-length'), 'HEAD 的声明长度被改坏')
        self.assertEqual(b'', joined(bodies))
        self.assertEqual([False], [m['more_body'] for m in bodies])

    def test_small_and_incompressible_bodies_stay_plain(self):
        start, bodies, _ = run(http_compress.TextCompressionMiddleware, hscope(),
                               chunks=[b'short text'])
        self.assertNotIn('content-encoding', header_map(start))
        self.assertEqual(b'short text', joined(bodies))

        # 白名单命中但 gzip 变大（高熵内容）：必须回退成原文，不能硬发一份更大的 gzip。
        # 必须是真空随机：早先用 (i*7919)%251 造「伪随机」，gzip 后仍有 322/4000，
        # 压得动 → 断言形同虚设。
        noisy = os.urandom(4000)
        while len(gzip.compress(noisy, 6)) <= len(noisy):
            noisy = os.urandom(4000)
        start, bodies, _ = run(http_compress.TextCompressionMiddleware, hscope(),
                               chunks=[noisy])
        self.assertNotIn('content-encoding', header_map(start),
                         '压不动的内容也被标了 gzip：客户端会拿到更大的载荷')
        self.assertEqual(noisy, joined(bodies))

    def test_oversized_text_streams_out_uncompressed(self):
        big = b'a' * (http_compress.MAX_BUFFER + 4096)
        halves = [big[:len(big) // 2], big[len(big) // 2:]]
        start, bodies, _ = run(http_compress.TextCompressionMiddleware, hscope(),
                               headers=[('content-type', 'text/html'),
                                        ('content-length', str(len(big)))], chunks=halves)
        self.assertNotIn('content-encoding', header_map(start), '超上限仍在缓冲压缩')
        self.assertEqual(str(len(big)), header_map(start).get('content-length'))
        self.assertEqual(big, joined(bodies))
        self.assertEqual([True, False], [m['more_body'] for m in bodies],
                         '分块转发的 more_body 标志被打乱，连接会一直挂着')

    def test_other_headers_survive_and_vary_is_merged_once(self):
        text = (b'/* ' + b'padding ' * 900)
        for vary, expect in ((None, 'Accept-Encoding'),
                             ('Origin', 'Origin, Accept-Encoding'),
                             ('accept-encoding', 'accept-encoding'),
                             ('*', '*')):
            headers = [('content-type', 'text/css'), ('cache-control', 'public, max-age=31536000, immutable')]
            if vary:
                headers.append(('vary', vary))
            start, bodies, _ = run(http_compress.TextCompressionMiddleware, hscope(),
                                   headers=headers, chunks=[text])
            got = header_map(start)
            self.assertEqual('gzip', got.get('content-encoding'))
            self.assertEqual(expect, got.get('vary'), 'Vary 要么漏合并、要么重复追加')
            self.assertEqual('public, max-age=31536000, immutable', got.get('cache-control'))
            self.assertEqual(str(len(joined(bodies))), got.get('content-length'))
            self.assertEqual(text, gzip.decompress(joined(bodies)))


class CompressionBehaviorTests(unittest.TestCase):
    def test_multi_chunk_text_is_gzipped_with_correct_length(self):
        text = b'line\n' * 2000
        chunks = [text[:1500], text[1500:3000], text[3000:]]
        start, bodies, _ = run(http_compress.TextCompressionMiddleware, hscope(),
                               chunks=chunks)
        got = header_map(start)
        packed = joined(bodies)
        self.assertEqual('gzip', got.get('content-encoding'))
        self.assertEqual(str(len(packed)), got.get('content-length'),
                         'Content-Length 仍是未压缩长度，客户端会截断或挂住')
        self.assertEqual(text, gzip.decompress(packed))
        self.assertEqual([False], [m['more_body'] for m in bodies])

    def test_websocket_and_lifespan_scopes_are_untouched(self):
        accept = {'type': 'websocket.accept'}

        async def downstream(scope, receive, send):
            await send(accept)

        async def receive():
            return {'type': 'websocket.connect'}

        for scope in ({'type': 'websocket', 'headers': [(b'accept-encoding', b'gzip')]},
                      {'type': 'lifespan', 'headers': []}):
            seen = []

            async def capture(message):
                seen.append(message)

            async def go():
                await http_compress.TextCompressionMiddleware(downstream)(scope, receive, capture)

            asyncio.run(go())
            self.assertEqual([accept], seen, '%s 作用域被当成 http 响应处理了' % scope['type'])
            self.assertIs(accept, seen[0])

    def test_install_uses_the_real_add_middleware_hook(self):
        class Dummy:
            def __init__(self):
                self.added = []

            def add_middleware(self, cls):
                self.added.append(cls)

        dummy = Dummy()
        self.assertIs(dummy, http_compress.install(dummy))
        self.assertEqual([http_compress.TextCompressionMiddleware], dummy.added)


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class CompressedHTTPTests(unittest.TestCase):
    """真实 HTTP 上的 L14 契约：文本压缩、图片不动。"""

    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        root = Path(cls.temp.name)
        cls.library = root / 'library'
        (cls.library / 'cat').mkdir(parents=True)
        from PIL import Image
        # 高熵、且必须明显大于 MINIMUM_SIZE：64×64 纯色 JPEG 只有 ~1KB，会先被
        # 「太小不值得压」挡下，image/jpeg 的白名单断言就成了空转。
        noise = Image.frombytes('RGB', (320, 320), os.urandom(320 * 320 * 3))
        noise.save(cls.library / 'cat' / 'a.jpg', 'JPEG', quality=95)

        cls.config_path = root / 'config.yaml'
        cls.config_path.write_text('public_api:\n  enabled: true\n  api_key: %s\n' % KEY,
                                   encoding='utf-8')
        routes = list(webapi.web_app.router.routes)
        route_patch = patch.object(
            webapi.web_app.router, 'routes',
            [r for r in routes if getattr(r, 'path', None) != '/images'])
        route_patch.start()
        cls.addClassCleanup(route_patch.stop)
        from fastapi.staticfiles import StaticFiles
        webapi.web_app.mount('/images', StaticFiles(directory=cls.library))

        env = patch.dict(os.environ, {'TG_DATA_DIR': str(root), 'TG_CONFIG': str(cls.config_path),
                                      'TG_LIBRARY_DIR': str(cls.library)})
        env.start()
        cls.addClassCleanup(env.stop)
        patches = [patch.object(webapi, 'LIBRARY_DIR', cls.library),
                   patch.object(webapi, 'THUMBS_DIR', root / 'thumbs')]
        for handle in patches:
            handle.start()
            cls.addClassCleanup(handle.stop)

        cls.sock = socket.socket()
        cls.sock.bind(('127.0.0.1', 0))
        cls.base = 'http://127.0.0.1:%d' % cls.sock.getsockname()[1]
        cls.server = uvicorn.Server(uvicorn.Config(webapi.web_app, log_level='error',
                                                   lifespan='off'))
        cls.thread = threading.Thread(target=cls.server.run, kwargs={'sockets': [cls.sock]},
                                      daemon=True)
        cls.thread.start()
        cls.addClassCleanup(cls._stop_server)
        deadline = time.monotonic() + 10
        while not cls.server.started:
            if time.monotonic() > deadline:
                raise AssertionError('uvicorn 未在 10s 内起来')
            time.sleep(0.01)

    @classmethod
    def _stop_server(cls):
        cls.server.should_exit = True
        cls.server.force_exit = True
        cls.thread.join(timeout=10)
        cls.sock.close()
        webapi.close_all_read_conns()

    def setUp(self):
        self.enterContext(patch.object(webapi, '_PUBLIC_KEY_CACHE', {}))
        self.enterContext(patch.object(webapi, '_TAG_COUNTS_CACHE', {'ts': 0, 'items': []}))
        self.enterContext(patch.object(webapi, '_RATE_BUCKETS', {}))

    def fetch(self, path, accept='gzip', timeout=15):
        headers = {} if accept is None else {'Accept-Encoding': accept}
        request = urllib.request.Request(self.base + path, headers=headers, method='GET')
        opener = urllib.request.build_opener(_NoRedirects())
        try:
            with opener.open(request, timeout=timeout) as response:
                # 不要把 headers 转成 dict：uvicorn/h11 上线时把响应头统一成小写，
                # dict  lookup 会变成大小写敏感，`Content-Encoding` 永远读不到（首轮 4 红）。
                # email.message.Message 本身就是大小写无关的，和真实客户端一致。
                return response.status, response.headers, response.read()
        except urllib.error.HTTPError as error:
            result = (error.code, error.headers, error.read())
            error.close()
            return result

    def asset(self, name):
        return (Path(webapi.ADMIN_STATIC_DIR) / name).read_bytes()

    def _dist_asset(self, suffix):
        """找一个带指定后缀的 Vite 产物（批次 2：CSS/JS 全在 /assets/* 下）。"""
        assets = Path(webapi.FRONTEND_DIST_DIR) / "assets"
        for name in sorted(os.listdir(assets)):
            if name.endswith(suffix):
                return "/assets/" + name, (assets / name).read_bytes()
        raise AssertionError("no dist asset with suffix %s" % suffix)

    def test_css_is_gzipped_and_round_trips(self):
        path, raw = self._dist_asset(".css")
        status, headers, body = self.fetch(path)
        self.assertEqual(200, status)
        self.assertEqual('gzip', headers.get('Content-Encoding'))
        self.assertEqual(str(len(body)), headers.get('Content-Length'))
        self.assertIn('Accept-Encoding', headers.get('Vary', ''))
        self.assertEqual('public, max-age=31536000, immutable', headers.get('Cache-Control'))
        self.assertEqual(raw, gzip.decompress(body))
        self.assertLess(len(body), len(raw) * 0.5, 'CSS 压缩后没减一半，白名单或等级被改坏了')

    def test_css_is_plain_without_accept_encoding(self):
        path, raw = self._dist_asset(".css")
        status, headers, body = self.fetch(path, accept=None)
        self.assertEqual(200, status)
        self.assertIsNone(headers.get('Content-Encoding'))
        self.assertEqual(raw, body)

    def test_page_script_and_json_are_compressed(self):
        path, raw = self._dist_asset(".js")
        status, headers, body = self.fetch(path)
        self.assertEqual(200, status)
        self.assertEqual('gzip', headers.get('Content-Encoding'))
        self.assertEqual(raw, gzip.decompress(body))
        self.assertLess(len(body), len(raw), 'JS 没有被压小')

    def test_public_page_html_is_compressed_and_byte_identical(self):
        """门户 / 图库的首屏 HTML 由 Vite 产物提供（app/webapi.py::_serve_dist_html）。

        产物只有 ~1KB（骨架 + 入口脚本），刚好在 http_compress.MINIMUM_SIZE(1024) 之上；
        掉到阈值以下就不会再压，那时这条会红——红得对，因为首屏压缩是明确的口径。
        """
        for path, name in (('/gallery', 'gallery.html'), ('/', 'portal.html')):
            with open(os.path.join(webapi.FRONTEND_DIST_DIR, name), 'rb') as fh:
                raw = fh.read()
            status, headers, body = self.fetch(path)
            self.assertEqual(200, status, path)
            self.assertEqual('gzip', headers.get('Content-Encoding'),
                             '%s 首屏 HTML 没走压缩' % path)
            self.assertEqual(str(len(body)), headers.get('Content-Length'))
            self.assertEqual(raw, gzip.decompress(body), '%s 压缩后字节与产物不一致' % path)
            self.assertLess(len(body), len(raw), '%s 没有被压小' % path)

    def test_small_json_error_stays_plain_but_parses(self):
        # 403 的 detail 只有一行，低于 MINIMUM_SIZE：必须原样发，而不是压完更大再让客户端解。
        status, headers, body = self.fetch('/api/tags?key=wrong')
        self.assertEqual(403, status)
        self.assertIsNone(headers.get('Content-Encoding'))
        self.assertIn('detail', json.loads(body.decode('utf-8')))

    def test_jpeg_over_http_is_never_compressed(self):
        # 这条就是 L14 撤回时点名的回归：0.46 的 GZipMiddleware 会给 image/jpeg 加 gzip。
        # /images 受 protect_media 鉴权，必须带 key，否则拿到的是 403（口径见
        # tests/test_webapi_public_http.py）。
        status, headers, body = self.fetch('/images/cat/a.jpg?key=%s' % KEY)
        self.assertEqual(200, status)
        self.assertGreater(len(body), http_compress.MINIMUM_SIZE,
                           '测试图太小，白名单没被真正走到（先撞的是 MINIMUM_SIZE）')
        self.assertIsNone(headers.get('Content-Encoding'),
                          'image/jpeg 被压了：1 核容器在给每张图烧 CPU')
        self.assertTrue(body.startswith(JPEG_MAGIC), 'JPEG 字节被改写')
        self.assertEqual(str(len(body)), headers.get('Content-Length'))
    def test_versioned_assets_keep_immutable_pages_stay_no_store(self):
        """真实 HTTP 上才看得见的缓存回归（本文件首轮把它抓出来的）。

        `tests/test_admin_page_routes.py:241` 直接调 endpoint，绕过了 `protect_media`，
        所以它能看到 immutable；经中间件后 `/admin.css`、`/admin.js` 曾被前缀一刀切成
        no-store——M2 的内容 hash 永久缓存全部失效。反向也要钉住：没声明缓存头的路径
        仍然兜底 no-store，别把这条修成「随便缓存」。
        """
        # 批次 2：旧 /admin.css、/admin.js 已下线；immutable 缓存口径现在由 Vite 产物
        # （/assets/*）与 /ui-theme.js 承接。
        paths = [self._dist_asset(".css")[0], self._dist_asset(".js")[0]]
        for name in paths:
            status, headers, _ = self.fetch(name, accept=None)
            self.assertEqual(200, status, name)
            self.assertEqual('public, max-age=31536000, immutable',
                             headers.get('Cache-Control'), '%s 的 immutable 又被盖掉了' % name)
            self.assertEqual('same-origin', headers.get('Referrer-Policy'),
                             '%s 丢了 Referrer-Policy：豁免分支只该跳过 Cache-Control' % name)
        # /ui-theme.js 仍是 static 资产，只钉 immutable（不在 /admin 前缀保护分支内）
        status, headers, _ = self.fetch('/ui-theme.js', accept=None)
        self.assertEqual(200, status)
        self.assertEqual('public, max-age=31536000, immutable', headers.get('Cache-Control'))
        status, headers, _ = self.fetch('/api/tags?key=wrong', accept=None)
        self.assertEqual(403, status)
        self.assertEqual('private, no-store', headers.get('Cache-Control'),
                         '未声明缓存头的 /api/ 兜底被一起放掉了')


if __name__ == '__main__':
    unittest.main()
