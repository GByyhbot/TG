# -*- coding: utf-8 -*-
"""回收站彻底删除护栏（2026-11-21）。

覆盖：单张 purge 的状态收敛与文件/缩略图删除、images 行与哈希保留、
purge-all、moving/restoring 跳过、路由层未登录拒绝与鉴权后的端到端 purge。
purge 语义必须与 similar_review.maintain() 的 7 天过期路径逐字一致。
"""
import asyncio
import tempfile
import unittest
from pathlib import Path

from app.db import Database
from app import similar_review as review


class _Server:
    """鉴权失败的最小 server 桩：验证未登录拒绝。"""
    username = "admin"
    password = "test-password"
    csrf_token = "valid-token"

    def session_csrf(self, _credential):
        return self.csrf_token


    def _auth_blocked(self, _address):
        return False

    def _authorized(self, _header):
        return False

    def _clear_auth_failures(self, _address):
        pass

    def _record_auth_failure(self, _address):
        pass


class _AuthedServer(_Server):
    """鉴权通过并挂载真实 DB 的 server 桩：验证路由端到端。"""

    def __init__(self, data_dir, db):
        self.data_dir = Path(data_dir)
        self._db = db

    def _authorized(self, _header):
        return True

    def db_callback(self):
        return self._db


def _request(path, method="GET", body=b""):
    from starlette.requests import Request

    delivered = False

    async def receive():
        nonlocal delivered
        if delivered:
            return {"type": "http.request", "body": b"", "more_body": False}
        delivered = True
        return {"type": "http.request", "body": body, "more_body": False}

    return Request(
        {
            "type": "http",
            "http_version": "1.1",
            "scheme": "http",
            "path": path,
            "raw_path": path.encode(),
            "query_string": b"",
            "method": method,
            # 认证方带凭据（M-09 后 CSRF 令牌由会话凭据派生，无凭据即 fail-closed）
            "headers": [(b"host", b"test"), (b"authorization", b"Basic ignored"), (b"content-type", b"application/x-www-form-urlencoded")],
            "client": ("127.0.0.1", 1234),
            "server": ("test", 80),
        },
        receive,
    )


def _endpoint(router, path, method):
    for route in router.routes:
        if route.path == path and method in route.methods:
            return route.endpoint
    raise AssertionError(f"route missing: {method} {path}")


class TrashPurgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db = Database(self.root / 'collector.db')
        for n in (1, 2):
            self.db.save_image_and_mark_processed(
                category='test', channel_key='c', channel_title='频道c', message_id=n,
                message_date=None, file_path=f'{n}.jpg', sha256=str(n),
                phash='0000000000000000', dhash=None, width=1, height=1, size_bytes=8)
            (self.root / f'{n}.jpg').write_bytes(b'original')
        review.recycle(self.db, self.root, self.root, 1)
        # 缩略图文件（与 maintain() 过期路径删除的同一位置）
        (self.root / 'thumbs').mkdir(exist_ok=True)
        (self.root / 'thumbs' / '1.jpg.webp').write_bytes(b'thumb')

    def tearDown(self):
        self.db.close()
        review.close_cached_connections()
        self.tmp.cleanup()

    def trash_state(self, image_id=1):
        with review.connect(self.root) as con:
            return con.execute('SELECT state FROM trash WHERE image_id=?', (image_id,)).fetchone()['state']

    def test_purge_single_converges_state_and_files(self):
        result = review.purge(self.db, self.root, self.root, 1)
        self.assertEqual(result, {'purged': 1, 'freed_bytes': 8, 'skipped': 0, 'reason': ''})
        self.assertEqual(self.trash_state(), 'expired')
        self.assertFalse((self.root / 'recycle-bin/1/original').exists())
        self.assertFalse((self.root / 'thumbs/1.jpg.webp').exists())
        # images 行与哈希保留，status 保持 'trashed'（防复采，既有设计）
        row = self.db.get_image_full(1)
        self.assertIsNotNone(row)
        self.assertEqual(row['status'], 'trashed')
        self.assertTrue(self.db.sha_exists('1'))

    def test_purge_all_clears_everything(self):
        review.recycle(self.db, self.root, self.root, 2)
        (self.root / 'thumbs' / '2.jpg.webp').write_bytes(b'thumb')
        result = review.purge_all(self.db, self.root, self.root)
        self.assertEqual(result['purged'], 2)
        self.assertEqual(result['freed_bytes'], 16)  # 2 × b'original'
        self.assertEqual(result['skipped'], 0)
        self.assertEqual(result['errors'], [])
        for n in (1, 2):
            self.assertFalse((self.root / f'recycle-bin/{n}/original').exists())
            self.assertFalse((self.root / f'thumbs/{n}.jpg.webp').exists())
            self.assertEqual(self.trash_state(n), 'expired')
            self.assertTrue(self.db.sha_exists(str(n)))

    def test_purge_skips_moving_and_restoring(self):
        with review.connect(self.root) as con:
            con.execute("UPDATE trash SET state='moving' WHERE image_id=1")
        result = review.purge(self.db, self.root, self.root, 1)
        self.assertEqual(result['purged'], 0)
        self.assertEqual(result['skipped'], 1)
        self.assertIn('moving', result['reason'])
        self.assertTrue((self.root / 'recycle-bin/1/original').exists())
        self.assertEqual(self.trash_state(), 'moving')

        with review.connect(self.root) as con:
            con.execute("UPDATE trash SET state='restoring' WHERE image_id=1")
        result = review.purge(self.db, self.root, self.root, 1)
        self.assertEqual(result['skipped'], 1)
        self.assertTrue((self.root / 'recycle-bin/1/original').exists())

    def test_purge_all_skips_moving_counts_restored_rows(self):
        review.recycle(self.db, self.root, self.root, 2)
        with review.connect(self.root) as con:
            con.execute("UPDATE trash SET state='moving' WHERE image_id=1")
        result = review.purge_all(self.db, self.root, self.root)
        self.assertEqual(result['purged'], 1)
        self.assertEqual(result['skipped'], 1)
        self.assertTrue((self.root / 'recycle-bin/1/original').exists())
        self.assertEqual(self.trash_state(1), 'moving')
        self.assertFalse((self.root / 'recycle-bin/2/original').exists())
        self.assertEqual(self.trash_state(2), 'expired')

    def test_purge_refuses_ambiguous_file_state(self):
        # 中断恢复形态：原位文件回来了、回收文件没了——不猜，拒绝删除
        (self.root / '1.jpg').write_bytes(b'original')
        (self.root / 'recycle-bin/1/original').unlink()
        with self.assertRaises(ValueError):
            review.purge(self.db, self.root, self.root, 1)
        self.assertEqual(self.trash_state(), 'trashed')
        self.assertTrue(self.db.sha_exists('1'))

    def test_list_items_limit_extension(self):
        review.recycle(self.db, self.root, self.root, 2)
        self.assertEqual(len(review.list_items(self.root, 'trash', limit=1)), 1)
        self.assertEqual(len(review.list_items(self.root, 'trash', limit=None)), 2)
        self.assertEqual(len(review.list_items(self.root, 'trash')), 2)  # 默认上限 100 兼容


class TrashRouteTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db = Database(self.root / 'collector.db')
        self.db.save_image_and_mark_processed(
            category='test', channel_key='c', channel_title='频道c', message_id=1,
            message_date=None, file_path='1.jpg', sha256='1',
            phash='0000000000000000', dhash=None, width=1, height=1, size_bytes=8)
        (self.root / '1.jpg').write_bytes(b'original')
        review.recycle(self.db, self.root, self.root, 1)

    def tearDown(self):
        self.db.close()
        review.close_cached_connections()
        self.tmp.cleanup()
        from app import junk_detect
        junk_detect.set_runtime(None, None, None)

    async def test_unauthenticated_requests_rejected(self):
        """未登录：页面路由回 200 + 匿名壳（data-auth="anonymous"，不含业务数据）；
        JSON 接口回 401。批次 2 起控制台是 SPA，页面壳里不再有登录表单 HTML。"""
        from app.admin_web import build_admin_router
        router = build_admin_router(_Server())
        for path, method in (('/admin/trash', 'GET'),):
            endpoint = _endpoint(router, path, method)
            result = endpoint(_request(path, method=method))
            response = await result if asyncio.iscoroutine(result) else result
            self.assertEqual(response.status_code, 200, path)
            body = response.body.decode('utf-8')
            self.assertIn('data-auth="anonymous"', body, f'{path} 未登录时应返回匿名壳')
            self.assertNotIn('data-auth="session"', body, path)
        # JSON 读接口：未登录 401（页面路由的 200+匿名壳不再给业务数据）
        endpoint = _endpoint(router, '/admin/trash/list', 'GET')
        result = endpoint(_request('/admin/trash/list'))
        response = await result if asyncio.iscoroutine(result) else result
        self.assertEqual(response.status_code, 401, '/admin/trash/list 未登录应回 401')

    async def test_authenticated_purge_via_decide_route(self):
        from app import junk_detect
        from app.admin_web import build_admin_router
        junk_detect.set_runtime(None, self.root, self.root)
        router = build_admin_router(_AuthedServer(self.root, self.db))
        endpoint = _endpoint(router, '/admin/similar/decide', 'POST')
        response = await endpoint(_request(
            '/admin/similar/decide', method='POST', body=b'csrf=valid-token&action=purge&ids=1'))
        self.assertEqual(response.status_code, 200)
        import json
        payload = json.loads(response.body.decode('utf-8'))
        self.assertTrue(payload['ok'])
        self.assertEqual(payload['done'], [1])
        self.assertEqual(payload['purged'], 1)
        self.assertEqual(payload['freed_bytes'], 8)
        self.assertEqual(payload['skipped'], 0)
        self.assertFalse((self.root / 'recycle-bin/1/original').exists())
        self.assertTrue(self.db.sha_exists('1'))
        with review.connect(self.root) as con:
            state = con.execute('SELECT state FROM trash WHERE image_id=1').fetchone()['state']
        self.assertEqual(state, 'expired')

    async def test_authenticated_purge_all_via_decide_route(self):
        from app import junk_detect
        from app.admin_web import build_admin_router
        junk_detect.set_runtime(None, self.root, self.root)
        router = build_admin_router(_AuthedServer(self.root, self.db))
        endpoint = _endpoint(router, '/admin/similar/decide', 'POST')
        response = await endpoint(_request(
            '/admin/similar/decide', method='POST', body=b'csrf=valid-token&action=purge-all'))
        self.assertEqual(response.status_code, 200)
        import json
        payload = json.loads(response.body.decode('utf-8'))
        self.assertTrue(payload['ok'])
        self.assertEqual(payload['purged'], 1)
        self.assertEqual(payload['freed_bytes'], 8)
        self.assertFalse((self.root / 'recycle-bin/1/original').exists())

    async def test_trash_list_route_reports_space_and_meta(self):
        from app import junk_detect
        from app.admin_web import build_admin_router
        junk_detect.set_runtime(None, self.root, self.root)
        router = build_admin_router(_AuthedServer(self.root, self.db))
        endpoint = _endpoint(router, '/admin/trash/list', 'GET')
        response = await endpoint(_request('/admin/trash/list'))
        self.assertEqual(response.status_code, 200)
        import json
        payload = json.loads(response.body.decode('utf-8'))
        self.assertEqual(payload['total'], 1)
        self.assertEqual(payload['total_bytes'], 8)
        self.assertEqual(payload['retain_days'], 7)
        item = payload['items'][0]
        self.assertEqual(item['image_id_info']['file_path'], '1.jpg')
        self.assertEqual(item['image_id_info']['category'], 'test')
        self.assertEqual(item['image_id_info']['channel_title'], '频道c')

    async def test_trash_page_route_serves_page(self):
        from app.admin_web import build_admin_router
        router = build_admin_router(_AuthedServer(self.root, self.db))
        endpoint = _endpoint(router, '/admin/trash', 'GET')
        result = endpoint(_request('/admin/trash'))
        response = await result if asyncio.iscoroutine(result) else result
        self.assertEqual(response.status_code, 200)
        body = response.body.decode('utf-8')
        self.assertIn('data-auth="session"', body, '已登录应返回应用壳')
        self.assertIn('type="module"', body, '壳应加载 Vite 入口脚本')
        self.assertNotIn('name="password"', body, '应用壳不应含登录表单')


if __name__ == '__main__':
    unittest.main()
