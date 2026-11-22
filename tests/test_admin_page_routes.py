# -*- coding: utf-8 -*-
"""全页路由冒烟守卫：每个管理页面路由在桩数据下 GET 必须 200。

背景：2026-11-22 ai-classify 页 500——弹窗替换在 f-string 模板里残留
{danger:true} 被当格式化字段（NameError: danger），容器内 267 测试全绿
却漏掉整页 500，缺的正是这层「整页渲染」冒烟。
"""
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
            response = await endpoint(_request(path))
            body = response.body.decode('utf-8', 'replace')
            if response.status_code != 200:
                failures.append(f'{path} -> {response.status_code}（{body[:200]}）')
            elif 'ui-dialog.js' not in body and path not in ('/admin/similar', '/admin/trash'):
                failures.append(f'{path} 200 但缺 ui-dialog.js 引入')
        self.assertEqual(failures, [])

    async def test_ai_classify_page_renders_danger_button(self):
        from app.admin_web import build_admin_router
        router = build_admin_router(_StubServer(self.root, self.db))
        response = await _endpoint(router, '/admin/ai-classify')(_request('/admin/ai-classify'))
        body = response.body.decode('utf-8', 'replace')
        # f-string 转义后的产物：HTML 中应为字面 {danger:true}（合法 JS 对象参数）
        self.assertIn('删除分类数据重新识别', body)
        self.assertIn('{danger:true}', body)
        self.assertNotIn('NameError', body)


if __name__ == '__main__':
    unittest.main()
