import asyncio
import importlib.util
import os
import re
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch, AsyncMock

from app.db import Database
from app.migrations import migrate_review, REVIEW_SCHEMA
from app import ai_jobs


def _script(path, script):
    """执行 SQL 脚本并确保连接关闭（Windows 下句柄必须释放）。"""
    con = sqlite3.connect(path)
    try:
        con.executescript(script)
    finally:
        con.close()


def _exec(path, sql, args=()):
    """执行单条 SQL 并提交、关闭连接。"""
    con = sqlite3.connect(path)
    try:
        con.execute(sql, args)
        con.commit()
    finally:
        con.close()


def _fetch(path, sql, args=()):
    """查询并立即关闭连接。"""
    con = sqlite3.connect(path)
    try:
        return con.execute(sql, args).fetchall()
    finally:
        con.close()


class MigrationTests(unittest.TestCase):
    def test_nonempty_destination_merges_missing_rows_and_preserves_source(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            old, new = root / 'similar-review.db', root / 'collector.db'
            for file, number in [(old, 1), (new, 2)]:
                _script(file, REVIEW_SCHEMA)
                _exec(file, "INSERT INTO trash VALUES (?,?,'active','trashed',10)", (number, str(number)))
            self.assertEqual(migrate_review(new)['migrated'], 1)
            self.assertTrue(old.exists())
            self.assertEqual(_fetch(new, 'SELECT count(*) FROM trash')[0][0], 2)
            _exec(new, "UPDATE trash SET state='restored' WHERE image_id=1")
            self.assertTrue(migrate_review(new)['skipped'])

    def test_conflict_rolls_back_partial_merge(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            old, new = root / 'similar-review.db', root / 'collector.db'
            for file in (old, new):
                _script(file, REVIEW_SCHEMA)
            for image_id, fp in [(1, 'a'), (2, 'b')]:
                _exec(old, "INSERT INTO trash VALUES (?,?,'active','trashed',10)", (image_id, fp))
            _exec(new, "INSERT INTO trash VALUES (2,'b','active','restored',10)")
            with self.assertRaisesRegex(RuntimeError, '冲突'):
                migrate_review(new)
            self.assertEqual(_fetch(new, 'SELECT image_id,state FROM trash'), [(2, 'restored')])
            self.assertEqual(_fetch(new, 'SELECT count(*) FROM schema_migrations')[0][0], 0)


class AIQueueTests(unittest.IsolatedAsyncioTestCase):
    async def test_summary_separates_retry_wait_and_missing_and_paused(self):
        version = ai_jobs.version_for(self.cfg)
        self.db.prepare_ai_queue(version)
        ai_jobs.record_result(self.db, 1, version, 'missing', error='missing file')
        retry = self.db.conn.execute('SELECT retry_at FROM image_ai_results').fetchone()[0]
        summary = ai_jobs.queue_summary(self.db, paused=True, now=retry-1)
        self.assertEqual((summary['missing'],summary['retry_waiting'],summary['retry_due']), (1,1,0))
        self.assertEqual(summary['next_retry'], retry)
        self.assertTrue(summary['paused'])
        self.assertEqual(summary['last_error'], 'missing file')
        self.assertEqual(ai_jobs.queue_summary(self.db, now=retry+1)['retry_due'], 1)

    async def test_summary_counts_mixed_states_and_splits_due_vs_waiting(self):
        version = ai_jobs.version_for(self.cfg)
        self.db.prepare_ai_queue(version)
        for n in range(2, 6):
            self.db.save_image_and_mark_processed(category='test', channel_key='c', channel_title='c',
                message_id=n, message_date=None, file_path=f'{n}.jpg', sha256=f'h{n}', phash=None, dhash=None,
                width=100, height=100, size_bytes=100, tags='', tag_sources={})
            (self.root / f'{n}.jpg').write_bytes(b'x')
        self.db.prepare_ai_queue(version)
        ai_jobs.record_result(self.db, 1, version, 'succeeded', tags=['t'])
        ai_jobs.record_result(self.db, 2, version, 'no_hit')
        ai_jobs.record_result(self.db, 3, version, 'failed', error='clip error')
        ai_jobs.record_result(self.db, 4, version, 'missing', error='file gone')
        ai_jobs.record_result(self.db, 5, version, 'failed', error='oom')
        now = time.time()
        future, past = now + 600, now - 60
        with self.db.conn:
            self.db.conn.execute('UPDATE image_ai_results SET retry_at=? WHERE image_id=3', (future,))
            self.db.conn.execute('UPDATE image_ai_results SET retry_at=? WHERE image_id=4', (past,))
            self.db.conn.execute('UPDATE image_ai_results SET retry_at=? WHERE image_id=5', (past,))
        summary = ai_jobs.queue_summary(self.db, now=now)
        self.assertEqual((summary['pending'], summary['succeeded'], summary['no_hit']), (0, 1, 1))
        self.assertEqual((summary['failed'], summary['missing']), (2, 1))
        self.assertEqual((summary['retry_due'], summary['retry_waiting']), (2, 1))
        self.assertEqual(summary['next_retry'], future)

    async def test_resource_wait_can_pause_without_classifying(self):
        stopped = []
        async def wait(): stopped.append(True)
        with patch.object(ai_jobs.ai, 'local_classify') as classify:
            result = await ai_jobs.classify_pending(self.db,self.root,self.cfg,asyncio.Lock(),
                lambda:bool(stopped),wait_ready=wait)
        self.assertEqual(result['state'], 'paused')
        classify.assert_not_called()
        self.assertEqual(self.unclassified(), 1)

    async def test_cancel_during_inference_does_not_commit_stale_labels(self):
        stopped = []
        def infer(*args, **kwargs):
            stopped.append(True)
            return ['test']
        with patch.object(ai_jobs.ai, 'local_classify', side_effect=infer):
            result = await ai_jobs.classify_pending(
                self.db, self.root, self.cfg, asyncio.Lock(), lambda: bool(stopped))
        self.assertEqual(result['state'], 'paused')
        self.assertEqual(self.db.get_image_full(1)['tags'], 'manual')
        self.assertEqual(self.unclassified(), 1)
        self.assertEqual(len(ai_jobs.pending_rows(self.db, ai_jobs.version_for(self.cfg))), 1)

    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = Database(self.root / 'collector.db')
        self.cfg = {'enabled': True, 'keywords': [], 'labels': [{'name': 'test'}]}
        self.db.save_image_and_mark_processed(category='test', channel_key='c', channel_title='c',
            message_id=1, message_date=None, file_path='a.jpg', sha256='a', phash=None, dhash=None,
            width=100, height=100, size_bytes=100, tags='manual', tag_sources={'manual': ['manual']})
        (self.root / 'a.jpg').write_bytes(b'fixture')

    def unclassified(self):
        return self.db.conn.execute(
            "SELECT COUNT(*) FROM images WHERE status='active' AND ai_scanned=0"
        ).fetchone()[0]

    async def asyncTearDown(self):
        self.db.close()
        self.temp.cleanup()

    async def test_disabled_does_not_mark_scanned(self):
        result = await ai_jobs.classify_pending(self.db, self.root, {'enabled': False}, asyncio.Lock(), lambda: False)
        self.assertEqual(result['state'], 'paused')
        self.assertEqual(self.unclassified(), 1)

    async def test_version_change_reprocesses_and_preserves_manual_tags(self):
        lock = asyncio.Lock()
        with patch.object(ai_jobs.ai, 'local_classify', return_value=['test']):
            first = await ai_jobs.classify_pending(self.db, self.root, self.cfg, lock, lambda: False)
            second = await ai_jobs.classify_pending(self.db, self.root, self.cfg, lock, lambda: False)
        self.assertEqual((first['scanned'], second['scanned']), (1, 0))
        changed = dict(self.cfg, keywords=[{'test': 'changed'}])
        with patch.object(ai_jobs.ai, 'local_classify', return_value=[]):
            third = await ai_jobs.classify_pending(self.db, self.root, changed, lock, lambda: False)
        self.assertEqual(third['scanned'], 1)
        self.assertEqual(self.db.get_image_full(1)['tags'], 'manual')
        state = self.db.conn.execute('SELECT state,version FROM image_ai_results').fetchone()
        self.assertEqual(state['state'], 'no_hit')
        self.assertEqual(state['version'], ai_jobs.version_for(changed))

    async def test_missing_file_remains_retryable(self):
        (self.root / 'a.jpg').unlink()
        result = await ai_jobs.classify_pending(self.db, self.root, self.cfg, asyncio.Lock(), lambda: False)
        self.assertEqual(result['state'], 'partial')
        self.assertEqual(self.unclassified(), 1)
        row = self.db.conn.execute('SELECT * FROM image_ai_results').fetchone()
        self.assertEqual(row['state'], 'missing')
        self.assertGreater(row['retry_at'], time.time())
        self.assertEqual(ai_jobs.pending_rows(self.db, ai_jobs.version_for(self.cfg)), [])

    async def test_waiting_for_model_does_not_hold_database_or_ingest_lock(self):
        lock = asyncio.Lock()
        await lock.acquire()
        with patch.object(ai_jobs.ai, 'local_classify', return_value=[]):
            task = asyncio.create_task(ai_jobs.classify_pending(self.db, self.root, self.cfg, lock, lambda: False))
            await asyncio.sleep(0.01)
            self.assertFalse(task.done())
            self.db.save_image_and_mark_processed(category='test', channel_key='c', channel_title='c',
                message_id=2, message_date=None, file_path='b.jpg', sha256='b', phash=None, dhash=None,
                width=100, height=100, size_bytes=100)
            self.assertTrue(self.db.is_processed('c', 2))
            lock.release()
            await task

    async def test_failure_retries_without_marking_success(self):
        with patch.object(ai_jobs.ai, 'local_classify', side_effect=RuntimeError('model unavailable')):
            result = await ai_jobs.classify_pending(self.db, self.root, self.cfg, asyncio.Lock(), lambda: False)
        self.assertEqual(result['failures'], 1)
        self.assertEqual(self.db.get_image_full(1)['tags'], 'manual')
        self.assertEqual(self.unclassified(), 1)

    async def test_new_images_are_enqueued_without_rescanning_images(self):
        version = ai_jobs.version_for(self.cfg)
        self.assertTrue(self.db.prepare_ai_queue(version))
        self.assertFalse(self.db.prepare_ai_queue(version))
        self.db.save_image_and_mark_processed(
            category='test', channel_key='c', channel_title='c', message_id=2,
            message_date=None, file_path='b.jpg', sha256='b', phash=None,
            dhash=None, width=100, height=100, size_bytes=100,
        )
        row = self.db.conn.execute(
            'SELECT version,state FROM image_ai_results WHERE image_id=2'
        ).fetchone()
        self.assertEqual((row['version'], row['state']), (version, 'pending'))
        pending = ai_jobs.pending_rows(self.db, version)
        self.assertEqual([item['id'] for item in pending], [1, 2])

    async def test_version_change_requeues_once(self):
        first = ai_jobs.version_for(self.cfg)
        changed = ai_jobs.version_for(dict(self.cfg, keywords=[{'x': 'y'}]))
        self.db.prepare_ai_queue(first)
        ai_jobs.record_result(self.db, 1, first, 'no_hit')
        self.assertTrue(self.db.prepare_ai_queue(changed))
        row = self.db.conn.execute(
            'SELECT version,state,attempts FROM image_ai_results WHERE image_id=1'
        ).fetchone()
        self.assertEqual((row['version'], row['state'], row['attempts']),
                         (changed, 'pending', 0))
        self.assertFalse(self.db.prepare_ai_queue(changed))


class PermissionTests(unittest.IsolatedAsyncioTestCase):
    def request(self, path='/', query='', cookie='', method='GET'):
        from starlette.requests import Request
        return Request({'type': 'http', 'http_version': '1.1', 'scheme': 'http', 'path': path,
            'raw_path': path.encode(), 'query_string': query.encode(), 'method': method,
            'headers': [(b'host', b'test'), (b'cookie', cookie.encode())], 'server': ('test', 80)})

    async def test_disabled_key_fails_closed(self):
        from app import webapi
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'config.yaml'
            for contents in ('public_api: {enabled: false, api_key: "123456"}', 'public_api: {}', '['):
                path.write_text(contents)
                with patch.dict(os.environ, TG_CONFIG=str(path)), \
                        patch.object(webapi, '_PUBLIC_KEY_CACHE', {}):
                    self.assertEqual(webapi._public_api_key(), '')
                    with self.assertRaises(webapi.HTTPException):
                        webapi._check_auth('123456', self.request())

    async def test_read_key_cannot_mutate(self):
        from app import webapi
        with patch.object(webapi, '_public_api_key', return_value='reader'):
            webapi._check_auth('reader', self.request())
            with self.assertRaises(webapi.HTTPException):
                webapi._check_write_auth(self.request(query='key=reader', method='POST'))

    async def test_resource_requires_valid_unexpired_path_bound_link(self):
        from app import webapi
        from fastapi.responses import Response
        from urllib.parse import urlsplit
        downstream = AsyncMock(return_value=Response('ok'))
        with patch.object(webapi, '_public_api_key', return_value='reader'):
            response = await webapi.protect_media(self.request('/images/a.jpg'), downstream)
            self.assertEqual(response.status_code, 403)
            downstream.assert_not_awaited()
            url = urlsplit(webapi._signed_media_url('/images/a.jpg'))
            response = await webapi.protect_media(self.request(url.path, url.query), downstream)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers['cache-control'], 'private, no-store')
            response = await webapi.protect_media(self.request('/images/b.jpg', url.query), downstream)
            self.assertEqual(response.status_code, 403)
            with patch.object(webapi.time, 'time', return_value=time.time() + 1000):
                response = await webapi.protect_media(self.request(url.path, url.query), downstream)
            self.assertEqual(response.status_code, 403)


class ReleaseTests(unittest.TestCase):
    def test_release_manifest_never_uploads_runtime_configuration(self):
        path = Path(__file__).parents[1] / 'release.py'
        if not path.exists():
            self.skipTest('release driver is not installed in application images')
        spec = importlib.util.spec_from_file_location('release_driver', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        names = {p.relative_to(module.ROOT).as_posix() for p in module.collect()}
        self.assertTrue({'app/main.py', 'release.sh', 'release.py'} <= names)
        # docker-compose.yml 现在会上报：镜像门禁要按仓库那份算预算（见 test_release_readiness）。
        # 这里守的是真正危险的运行时状态——凭据与本机配置，它们连 stage 都不该进。
        self.assertFalse({'config.yaml', '.env', '.env.admin', '.env.deploy'} & names)

    def test_switch_phase_never_overwrites_deployed_compose(self):
        """上传到 stage 不等于覆盖部署：任何写向 $PROJECT_DIR 的路径都不能碰运行时配置。"""
        script = (Path(__file__).parents[1] / 'release.sh').read_text(encoding='utf-8')
        writes = [line.strip() for line in script.splitlines()
                  if '$PROJECT_DIR' in line
                  and re.search(r'(?:^|\s)(?:cp|rsync|mv|install|tee)\b|>>?\s*"?\$PROJECT_DIR', line)]
        self.assertTrue(writes, 'release.sh 不再把源码同步回项目目录，本测试失去对象')
        for line in writes:
            for protected in ('docker-compose.yml', 'config.yaml', '.env'):
                self.assertNotIn(protected, line,
                                 '切换阶段会覆盖服务器上的 %s：%s' % (protected, line))
