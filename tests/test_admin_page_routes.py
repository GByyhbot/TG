# -*- coding: utf-8 -*-
"""全页路由冒烟守卫：每个管理页面路由在桩数据下 GET 必须 200。

背景：2026-11-22 ai-classify 页 500——弹窗替换在 f-string 模板里残留
{danger:true} 被当格式化字段（NameError: danger），容器内 267 测试全绿
却漏掉整页 500，缺的正是这层「整页渲染」冒烟。

M11 之后本文件兼管两件事：逐页 200 仍然要冒烟，且页面不得再出现内联 <script>
（页内脚本一律带 ?v= 的静态文件，路由要真能取到并按内容永久缓存）。
"""
import asyncio
import re
import tempfile
import unittest
from pathlib import Path

from app.db import Database

PAGE_ROUTES = (
    '/admin', '/admin/categories', '/admin/tag-rules', '/admin/ai-classify',
    '/admin/api', '/admin/stats', '/admin/export', '/admin/junk',
    '/admin/similar', '/admin/trash',
)

AUTHED_HEADERS = None  # 由 _request 注入 Basic 认证


class _StubServer:
    """全管理页渲染所需的桩 server（数据均假/空）。"""

    username = 'admin'
    password = 'stub-password'
    csrf_token = 'stub-csrf-token'

    def session_csrf(self, _credential):
        return self.csrf_token

    data_dir = None  # setUp 注入

    def __init__(self, data_dir, db):
        self.data_dir = Path(data_dir)
        self._db_inst = db

    def _auth_blocked(self, _address):
        return False

    def _authorized(self, _header):
        return True

    def _clear_auth_failures(self, _address):
        pass

    def _record_auth_failure(self, _address):
        pass

    def db_callback(self):
        return self._db_inst

    def _db(self):
        return self._db_inst

    def _status(self):
        return {
            'healthy': True, 'telegram_connected': True, 'total_images': 3,
            'today_saved': 1, 'today_failed': 0, 'today_duplicate': 0,
            'monitored_channels': 1, 'database_size': '1 MB', 'database_backups': 0,
            'inference_backend': 'ort-cpu', 'inference_fallback_count': 0,
            'inference_last_fallback': '', 'uptime': '1 分钟',
            'last_image': {'time': '2026-11-22 09:00:00'},
            'background_jobs': [], 'recent_errors': [], 'recent_events': [],
            'channel_health': [], 'ai_classify': {}, 'similar_scan': {},
        }

    def _backup_names(self):
        return []

    def _load_channels(self):
        return []

    def _load_tag_rules(self):
        return []

    def _load_cleanup(self):
        return {}

    def _load_ai_classify(self):
        return {
            'enabled': True,
            'labels': ['cosplay', '美乳', '涩涩'],
            'keywords': {'cosplay': ['cos'], '美乳': ['美乳'], '涩涩': ['涩涩']},
            'model': {'enabled': True, 'model_path': '/data/model/cn_clip_visual.onnx',
                      'labels_emb': '/data/model/labels_emb.npy',
                      'strict_thresholds': {'cosplay': 0.43}},
            'nudenet': {'enabled': True, 'model_path': '/data/model/320n.onnx',
                        'conf_threshold': 0.6, 'tags': {}},
        }


def _request(path):
    from starlette.requests import Request

    delivered = False

    async def receive():
        nonlocal delivered
        if delivered:
            return {"type": "http.request", "body": b"", "more_body": False}
        delivered = True
        return {"type": "http.request", "body": b"", "more_body": False}

    import base64
    auth = base64.b64encode(b'admin:stub-password').decode()
    return Request({
        "type": "http", "http_version": "1.1", "scheme": "http",
        "path": path, "raw_path": path.encode(), "query_string": b"",
        "method": "GET",
        "headers": [(b"host", b"test"),
                    (b"authorization", ("Basic " + auth).encode())],
        "client": ("127.0.0.1", 1234), "server": ("test", 80),
    }, receive)


def _endpoint(router, path, method='GET'):
    for route in router.routes:
        if route.path == path and method in route.methods:
            return route.endpoint
    raise AssertionError(f'route missing: {method} {path}')


async def _invoke(endpoint, request):
    """兼容同步 def 处理器（H-07 转换后）与 async 处理器的统一调用。"""
    result = endpoint(request)
    if asyncio.iscoroutine(result):
        result = await result
    return result


class AdminPageRoutesSmokeTests(unittest.IsolatedAsyncioTestCase):
    """桩数据下逐条 GET 全部管理页面路由，断言 200（整页渲染冒烟）。"""

    def setUp(self):
        import tempfile
        from app import junk_detect
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db = Database(self.root / 'collector.db')
        self.db.save_image_and_mark_processed(
            category='cat', channel_key='c', channel_title='频道c', message_id=1,
            message_date=None, file_path='cat/1.jpg', sha256='sha-1',
            phash='0000000000000000', dhash=None, width=32, height=32, size_bytes=100)
        junk_detect.set_runtime(self.db, self.root, self.root)

    def tearDown(self):
        from app import junk_detect, similar_review
        junk_detect.set_runtime(None, None, None)
        similar_review.close_cached_connections()
        self.db.close()
        self.tmp.cleanup()

    async def test_every_page_route_renders_200(self):
        from app.admin_web import build_admin_router
        router = build_admin_router(_StubServer(self.root, self.db))
        failures = []
        for path in PAGE_ROUTES:
            endpoint = _endpoint(router, path)
            response = await _invoke(endpoint, _request(path))
            body = response.body.decode('utf-8', 'replace')
            if response.status_code != 200:
                failures.append(f'{path} -> {response.status_code}（{body[:200]}）')
            elif 'ui-dialog.js' not in body and path not in ('/admin/similar', '/admin/trash'):
                failures.append(f'{path} 200 但缺 ui-dialog.js 引入')
        self.assertEqual(failures, [])

    async def test_shell_wires_theme_before_styles(self):
        """批次 2 外壳接线：ui-theme.js 在令牌表之前 + 双值 theme-color + 品牌图标 + 子页签脚本。

        M10/M31 的落地契约；此前各页 head 里是 7 份内联引导脚本，改主题要动 7 处。"""
        from app.admin_web import build_admin_router
        router = build_admin_router(_StubServer(self.root, self.db))
        static_pages = ('/admin/similar', '/admin/trash')
        failures = []
        for path in PAGE_ROUTES:
            response = await _invoke(_endpoint(router, path), _request(path))
            body = response.body.decode('utf-8', 'replace')
            head = body[:body.find('</head>')]
            at = head.find('<script src="/ui-theme.js?v=')
            if at < 0:
                failures.append(f'{path} 未引入带版本的 ui-theme.js')
            elif head.find('/tokens.css') < at:
                failures.append(f'{path} ui-theme.js 不在样式表之前（首帧闪色）')
            for scheme, color in (('dark', '#0e1024'), ('light', '#eef0fa')):
                if f'media="(prefers-color-scheme: {scheme})" content="{color}"' not in head:
                    failures.append(f'{path} 缺 {scheme} 档 theme-color')
            if '<link rel="icon" href="/icon.svg"' not in head:
                failures.append(f'{path} 缺品牌图标')
            if path not in static_pages and '/admin-tabs.js?v=' not in body:
                failures.append(f'{path} 未引入 admin-tabs.js')
        self.assertEqual(failures, [])

    async def test_ai_classify_page_renders_danger_button(self):
        from app.admin_web import build_admin_router
        router = build_admin_router(_StubServer(self.root, self.db))
        response = await _invoke(
            _endpoint(router, '/admin/ai-classify'),
            _request('/admin/ai-classify'))
        body = response.body.decode('utf-8', 'replace')
        # f-string 转义后的产物：HTML 中应为字面 {danger:true}（合法 JS 对象参数）
        self.assertIn('删除分类数据重新识别', body)
        self.assertIn('{danger:true}', body)
        self.assertNotIn('NameError', body)

    async def test_admin_pages_ship_no_inline_script(self):
        """M11：控制台侧全部页面只引外链脚本，页内不再出现 <script> 体。

        内联脚本必须写在 f-string 里，每个花括号都得翻倍——少写一层就是整页 500
        （2026-11-22 的 `{danger:true}`）。挪成静态文件后这层风险从根上消失，
        本用例守的是「别再把它塞回去」。"""
        from app.admin_web import build_admin_router
        router = build_admin_router(_StubServer(self.root, self.db))
        failures = []
        for path in PAGE_ROUTES:
            if path in ('/admin/similar', '/admin/trash'):  # 静态 HTML 页不在 admin.py 模板里
                continue
            body = (await _invoke(_endpoint(router, path), _request(path))).body.decode('utf-8', 'replace')
            failures += [f'{path} 内联脚本 {tag}' for tag in re.findall(r'<script\b[^>]*>', body)
                         if 'src=' not in tag]
        self.assertEqual(failures, [])

    async def test_page_scripts_are_versioned_and_served(self):
        """M11：页内脚本 = 带内容版本号的静态文件，路由必须真取得到、且永久缓存。"""
        from app.admin_web import build_admin_router
        from app.webapi import web_app
        router = build_admin_router(_StubServer(self.root, self.db))
        pairs = {'/admin/stats': 'admin-stats.js', '/admin/junk': 'admin-junk.js',
                 '/admin/ai-classify': 'admin-ai.js'}
        for path, name in pairs.items():
            body = (await _invoke(_endpoint(router, path), _request(path))).body.decode('utf-8', 'replace')
            self.assertRegex(body, r'<script src="/%s\?v=[0-9a-f]{8}"></script>' % re.escape(name))
            response = _endpoint(web_app, '/' + name)()
            self.assertEqual(200, response.status_code, f'/{name} 取不到')
            self.assertIn('application/javascript', response.media_type)
            self.assertIn('immutable', response.headers.get('cache-control', ''))
            self.assertIn(b'function', response.body, f'/{name} 内容为空')


if __name__ == '__main__':
    unittest.main()
