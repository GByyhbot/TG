# -*- coding: utf-8 -*-
"""公开面四条路由的真实 HTTP 守卫：/api/tags、/api/categories、/api/random、/api/wallpaper。

这几条在仓里只有「契约/清单」级测试（tests/test_comments_and_api_key.py 用 AST 钉
查询串密钥接口清单，tests/test_hotfix_regressions.py 直接调 `webapi._rate_limit`），
没有一条从 socket 打过：中间件签名放行、`RequestValidationError` → 400 的异常处理器、
302 指向的签名 URL 能否真取到字节、按 IP 的限流，全都没被验证过。
IMPROVEMENT_PLAN §3 批次 7 第 2 项要求的正是这一层。

口径同 tests/test_gallery_http.py / tests/test_admin_asgi_stack.py：uvicorn 线程 + urllib，
不用 httpx（镜像里没有，见 tests/test_release_readiness.py 的导入白名单）。
"""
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
from PIL import Image

from app import webapi
from app.db import Database

API_KEY = 'public-stack-key'
JPEG_MAGIC = b'\xff\xd8\xff'


class _Result(object):
    def __init__(self, status, headers, body):
        self.status = status
        self.headers = headers
        self.body = body

    def json(self):
        import json
        return json.loads(self.body.decode('utf-8', 'replace') if isinstance(self.body, bytes)
                          else self.body)

    def location(self):
        return self.headers.get('Location', '')


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class PublicAPIHTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        root = Path(cls.temp.name)
        cls.root = root
        cls.library = root / 'library'
        for name, files in (('cat', ('a.jpg', 'b.jpg')), ('dog', ('c.jpg',))):
            folder = cls.library / name
            folder.mkdir(parents=True)
            for fn in files:
                Image.new('RGB', (24, 24), 'red' if name == 'cat' else 'blue').save(folder / fn)

        cls.config_path = root / 'config.yaml'
        cls.config_path.write_text(
            'public_api:\n  enabled: true\n  api_key: %s\n' % API_KEY, encoding='utf-8')

        cls.db = Database(root / 'collector.db')
        cls.addClassCleanup(cls.db.close)
        counter = 0
        for category, fn in (('cat', 'a.jpg'), ('cat', 'b.jpg'), ('dog', 'c.jpg')):
            counter += 1
            cls.db.save_image_and_mark_processed(
                category=category, channel_key='c', channel_title='c', message_id=counter,
                message_date=None, file_path='%s/%s' % (category, fn),
                sha256='sha-%d' % counter, phash=None, dhash=None, width=24, height=24,
                size_bytes=100)
        with cls.db._lock, cls.db.conn:
            rows = cls.db.conn.execute('SELECT id, file_path FROM images').fetchall()
            cls.image_ids = {row['file_path'].replace('\\', '/'): row['id'] for row in rows}
            # 同一张图、同一个标签，两个来源：计数必须按图去重（COUNT(DISTINCT image_id)），
            # 不然 2 张「红猫」会被数成 3 条。种子少了这行，变异体 COUNT(*) 也能过。
            for path in ('cat/a.jpg', 'cat/b.jpg'):
                for source in ('ai', 'rule'):
                    cls.db.conn.execute('INSERT OR IGNORE INTO image_tag_sources VALUES (?,?,?)',
                                        (cls.image_ids[path], '红猫', source))
            cls.db.conn.execute('INSERT OR IGNORE INTO image_tag_sources VALUES (?,?,?)',
                                (cls.image_ids['dog/c.jpg'], '蓝狗', 'ai'))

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
        library_patch = patch.object(webapi, 'LIBRARY_DIR', cls.library)
        thumbs_patch = patch.object(webapi, 'THUMBS_DIR', root / 'thumbs')
        library_patch.start()
        thumbs_patch.start()
        cls.addClassCleanup(library_patch.stop)
        cls.addClassCleanup(thumbs_patch.stop)

        cls.sock = socket.socket()
        cls.sock.bind(('127.0.0.1', 0))
        cls.base = 'http://127.0.0.1:%d' % cls.sock.getsockname()[1]
        cls.uvicorn = uvicorn.Server(uvicorn.Config(
            webapi.web_app, log_level='error', lifespan='off'))
        cls.thread = threading.Thread(target=cls.uvicorn.run,
                                      kwargs={'sockets': [cls.sock]}, daemon=True)
        cls.thread.start()
        cls.addClassCleanup(cls._stop_server)
        deadline = time.monotonic() + 10
        while not cls.uvicorn.started:
            if time.monotonic() > deadline:
                raise AssertionError('uvicorn 未在 10s 内起来')
            time.sleep(0.01)

    @classmethod
    def _stop_server(cls):
        cls.uvicorn.should_exit = True
        cls.uvicorn.force_exit = True
        cls.thread.join(timeout=10)
        cls.sock.close()
        webapi.close_all_read_conns()

    def setUp(self):
        self.enterContext(patch.object(webapi, '_MEDIA_POOL_CACHE', {'ts': 0, 'pool': []}))
        self.enterContext(patch.object(webapi, '_TAG_COUNTS_CACHE', {'ts': 0, 'items': []}))
        self.enterContext(patch.object(webapi, '_PUBLIC_KEY_CACHE', {}))
        self.enterContext(patch.object(webapi, '_RATE_BUCKETS', {}))

    def fetch(self, path, headers=None, follow=False, timeout=10):
        # Location 给的是绝对地址，不能再拼一次 base（拼了会请求
        # `http://base/http://host/...`，h11 直接 400）。
        url = path if path.startswith('http') else self.base + path
        request = urllib.request.Request(url, headers=headers or {}, method='GET')
        handlers = [] if follow else [_NoRedirects()]
        opener = urllib.request.build_opener(*handlers)
        try:
            with opener.open(request, timeout=timeout) as response:
                return _Result(response.status, response.headers, response.read())
        except urllib.error.HTTPError as error:
            result = _Result(error.code, error.headers, error.read())
            error.close()
            return result

    # ── /api/tags ────────────────────────────────
    def test_tag_counts_come_from_the_database_over_http(self):
        result = self.fetch('/api/tags?key=%s' % API_KEY)
        self.assertEqual(200, result.status, result.body[:200])
        payload = result.json()
        self.assertEqual(200, payload['code'])
        counts = {item['tag']: item['count'] for item in payload['data']}
        self.assertEqual({'红猫': 2, '蓝狗': 1}, counts,
                         '聚合口径不是「每图每标签去重计图数」')
        ordered = [item['count'] for item in payload['data']]
        self.assertEqual(sorted(ordered, reverse=True), ordered, '未按数量降序')
        limited = self.fetch('/api/tags?limit=1&key=%s' % API_KEY)
        self.assertEqual([{'tag': '红猫', 'count': 2}], limited.json()['data'],
                         'limit 没有截在降序头部，或按图去重的计数被来源数放大')

    def test_api_key_header_is_preferred_over_the_query_string(self):
        denied = self.fetch('/api/tags')
        self.assertEqual(403, denied.status, '没有密钥却返回了数据')
        header_only = self.fetch('/api/tags', headers={'X-API-Key': API_KEY})
        self.assertEqual(200, header_only.status, header_only.body[:200])
        # 头优先：查询串给错密钥时，带对的头必须仍然通过（L-14 的传递口径）。
        mixed = self.fetch('/api/tags?key=wrong', headers={'X-API-Key': API_KEY})
        self.assertEqual(200, mixed.status, mixed.body[:200])
        wrong_query = self.fetch('/api/tags?key=wrong')
        self.assertEqual(403, wrong_query.status)

    def test_out_of_range_limit_is_400_not_422(self):
        result = self.fetch('/api/tags?limit=0&key=%s' % API_KEY)
        self.assertEqual(400, result.status,
                         '异常处理器没把 FastAPI 的 422 收成 400：%s' % result.body[:200])
        self.assertIn('limit', result.json()['detail'])

    def test_missing_required_query_param_is_400(self):
        result = self.fetch('/api/image?key=%s' % API_KEY)
        self.assertEqual(400, result.status, result.body[:200])
        self.assertIn('type', result.json()['detail'])

    # ── /api/categories ──────────────────────────
    def test_categories_mix_directory_folders_and_ai_tags(self):
        result = self.fetch('/api/categories?api_key=%s' % API_KEY)
        self.assertEqual(200, result.status, result.body[:200])
        categories = result.json()['data']['categories']
        by_name = {item['name']: item for item in categories}
        self.assertIn('cat', by_name)
        self.assertEqual('category', by_name['cat']['kind'])
        self.assertIsNone(by_name['cat']['count'], '目录分类不该带计数（列表不扫描）')
        self.assertEqual('tag', by_name['红猫']['kind'])
        self.assertEqual(2, by_name['红猫']['count'])
        self.assertEqual('/api/random?type=cat&count=1&format=json', by_name['cat']['url'])
        self.assertEqual('/api/random?tag=%E7%BA%A2%E7%8C%AB&count=1&format=json',
                         by_name['红猫']['url'], '标签名未 URL 编码，含空格/中文的标签会拼坏')

    def test_categories_rejects_a_missing_or_wrong_key(self):
        for path in ('/api/categories', '/api/categories?api_key=wrong'):
            self.assertEqual(403, self.fetch(path).status, path)
        self.assertEqual(200, self.fetch(
            '/api/categories', headers={'X-API-Key': API_KEY}).status)

    # ── /api/random ──────────────────────────────
    def test_random_redirects_to_a_signed_url_that_serves_the_bytes(self):
        denied = self.fetch('/api/random')
        self.assertEqual(403, denied.status, '随机图接口不应免密')
        redirect = self.fetch('/api/random?api_key=%s' % API_KEY)
        self.assertEqual(302, redirect.status, redirect.body[:200])
        location = urllib.parse.urlparse(redirect.location())
        self.assertTrue(location.path.startswith('/images/'),
                        '302 没指向图库静态挂载：%s' % redirect.location())
        query = urllib.parse.parse_qs(location.query)
        for required in ('expires', 'sig'):
            self.assertIn(required, query, '签名 URL 缺 %r' % required)
        served = self.fetch(redirect.location(), follow=True)
        self.assertEqual(200, served.status, '签名 URL 取不到字节：%s' % redirect.location())
        self.assertTrue(served.body.startswith(JPEG_MAGIC), '取回来的不是 JPEG 字节')
        self.assertIn('private, no-store', served.headers.get('Cache-Control', ''))

    def test_signed_url_is_refused_without_a_valid_signature(self):
        redirect = self.fetch('/api/random?api_key=%s' % API_KEY)
        location = urllib.parse.urlparse(redirect.location())
        query = urllib.parse.parse_qs(location.query)
        expires = int(query['expires'][0])
        cases = {
            '裸路径（无 expires/sig）': (location.path, (403,)),
            '签名被换掉': ('%s?expires=%d&sig=%s' % (location.path, expires, '0' * 64), (403,)),
            '有效期越过 900s 上限': ('%s?expires=%d&sig=%s' % (
                location.path, int(time.time()) + 4000,
                webapi._media_signature(urllib.parse.unquote(location.path),
                                          int(time.time()) + 4000)), (403,)),
            # 大小写改动同时绕过中间件前缀匹配和 StaticFiles 挂载点，两种拒绝都可能：
            # 只要拿不到字节即可，不能要求具体状态码。
            '路径大小写被改动': ('%s?expires=%d&sig=%s'
                               % (location.path.upper(), expires, query['sig'][0]), (403, 404)),
        }
        for label, (path, allowed) in cases.items():
            refused = self.fetch(path)
            self.assertIn(refused.status, allowed,
                          '%s：期望 %s，实际 %d，body=%r' % (label, allowed, refused.status,
                                                          refused.body[:80]))
            self.assertFalse(refused.body.startswith(JPEG_MAGIC),
                             '%s：图库静态挂载被绕过签名直读（%s）' % (label, path))
        self.assertNotEqual(
            webapi._media_signature(urllib.parse.unquote(location.path), expires),
            webapi._media_signature(urllib.parse.unquote(location.path) + '/', expires),
            '签名没绑定路径，改一个字符也能读')

    def test_random_json_batch_returns_requested_count(self):
        # 钉住 type：不指定分类时随机图先选目录再选文件，池子大小随目录变化，
        # `count` 会被 min() 夹到不足 2 张（app/webapi.py 的「先均匀选目录」语义）。
        result = self.fetch('/api/random?api_key=%s&type=cat&format=json&count=2' % API_KEY)
        self.assertEqual(200, result.status, result.body[:200])
        payload = result.json()
        self.assertEqual(2, payload['count'])
        items = payload['data']['items']
        self.assertEqual(2, len(items))
        for item in items:
            self.assertEqual('cat', item['category'])
            self.assertTrue(item['url'].startswith('http://'), item['url'])
            signed = self.fetch(item['url'], follow=True)
            self.assertEqual(200, signed.status, '批量结果里的 url 拼不出来或签名失效')
            self.assertTrue(signed.body.startswith(JPEG_MAGIC))

    def test_random_single_json_shape_is_not_a_list(self):
        result = self.fetch('/api/random?api_key=%s&type=dog&format=json&count=5' % API_KEY)
        self.assertEqual(200, result.status, result.body[:200])
        payload = result.json()
        data = payload['data']
        self.assertNotIn('items', data,
                         '池子被 min() 夹到 1 张时仍返回了列表形态，消费端按 count 取数会拿到 None')
        self.assertNotIn('count', payload, '单对象形态里不该带 count 字段')
        self.assertEqual('dog', data['category'])
        self.assertEqual('c.jpg', data['filename'])
        self.assertTrue(data['url'].startswith('http://'), data['url'])

    def test_random_by_tag_uses_the_database(self):
        hit = self.fetch('/api/random?api_key=%s&tag=%s&format=json'
                         % (API_KEY, urllib.parse.quote('蓝狗')))
        self.assertEqual(200, hit.status, hit.body[:200])
        self.assertEqual('dog', hit.json()['data']['category'])
        miss = self.fetch('/api/random?api_key=%s&tag=%s' % (API_KEY, urllib.parse.quote('不存在')))
        self.assertEqual(404, miss.status, '无匹配标签应给 404 而不是空 200')

    def test_random_is_rate_limited_per_ip(self):
        self.assertEqual(120, webapi._RATE_LIMIT_RATE, '限流额度变了，下面的循环次数失去依据')
        path = '/api/random?api_key=%s&format=json' % API_KEY
        for index in range(webapi._RATE_LIMIT_RATE):
            self.assertEqual(200, self.fetch(path).status, '第 %d 次就被限流了' % (index + 1))
        limited = self.fetch(path)
        self.assertEqual(429, limited.status, '滑动窗口限流在真实 HTTP 上没生效')
        self.assertIn('过于频繁', limited.json()['detail'])

    # ── /api/wallpaper ───────────────────────────
    def test_wallpaper_is_public_and_limited_to_thirty_per_minute(self):
        redirect = self.fetch('/api/wallpaper')
        self.assertEqual(302, redirect.status, redirect.body[:200])
        served = self.fetch(redirect.location(), follow=True)
        self.assertEqual(200, served.status)
        self.assertTrue(served.body.startswith(JPEG_MAGIC))
        # 免密接口按 IP 限 30 次/分钟（app/webapi.py 的 `_rate_limit(ip, 30, 60)`）。
        # 额度若被改动，下面的断言会指名是哪一步炸的。
        for index in range(29):
            self.assertEqual(302, self.fetch('/api/wallpaper').status,
                             '第 %d 次就被限流了' % (index + 1))
        limited = self.fetch('/api/wallpaper')
        self.assertEqual(429, limited.status, '免密接口的第 31 次请求没有被限流')


if __name__ == '__main__':
    unittest.main()
