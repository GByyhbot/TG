import ast
import asyncio
import logging
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch, AsyncMock

from app import similar_review as review
from app.db import Database
from app.download_retry import cleanup_message_temp, download_media_with_retry
from app.preflight import validate
from app.release_images import obsolete_tags
from app.runtime_utils import anon_memory_bytes, background_block_reason, wait_for_background_resources


class RecoveryTests(unittest.TestCase):
    def test_interrupted_download_cleans_only_own_partial_before_retry(self):
        from types import SimpleNamespace
        attempts = []
        unrelated = self.root/'c_10.jpg'
        unrelated.write_bytes(b'other')
        partial = self.root/'c_1.jpg'
        async def download(**kwargs):
            attempts.append(1)
            if len(attempts)==1:
                partial.write_bytes(b'partial')
                raise OSError('connection lost')
            self.assertFalse(partial.exists())
            partial.write_bytes(b'complete')
            return str(partial)
        # T-04：跑的就是生产函数本体（协作者显式注入），不再是 main.py 的源码副本。
        result = asyncio.run(download_media_with_retry(
            SimpleNamespace(id=1,download_media=download),self.root/'c_1','c',
            {'retry_attempts':2,'retry_backoff_seconds':0},
            tmp_dir=self.root, limiter=SimpleNamespace(wait=AsyncMock()),
            logger=logging.getLogger('test')))
        self.assertEqual(Path(result).read_bytes(), b'complete')
        self.assertEqual(unrelated.read_bytes(), b'other')

    def test_zero_retry_attempts_still_downloads_once(self):
        # 管理台把重试数留空/填 0 时不能变成「一次都不下」：`max(1, x or 1)` 两层兜底都要在。
        from types import SimpleNamespace
        calls = []
        async def download(**kwargs):
            calls.append(1)
            return str(self.root/'c_3.jpg')
        result = asyncio.run(download_media_with_retry(
            SimpleNamespace(id=3,download_media=download),self.root/'c_3','c',
            {'retry_attempts':0,'retry_backoff_seconds':0},
            tmp_dir=self.root, limiter=SimpleNamespace(wait=AsyncMock()),
            logger=logging.getLogger('test')))
        self.assertEqual(1, len(calls), 'attempts=0 直接不进循环 = 采集静默不下载')
        self.assertEqual(str(self.root/'c_3.jpg'), result)

    def test_auth_key_duplicate_backs_up_session_once_and_stops_retrying(self):
        from types import SimpleNamespace
        from telethon.errors import AuthKeyDuplicatedError
        calls = []
        backups = []
        async def download(**kwargs):
            calls.append(1)
            raise AuthKeyDuplicatedError(SimpleNamespace())
        result = asyncio.run(download_media_with_retry(
            SimpleNamespace(id=7,download_media=download),self.root/'c_7','c',
            {'retry_attempts':3,'retry_backoff_seconds':0},
            tmp_dir=self.root, limiter=SimpleNamespace(wait=AsyncMock()),
            backup_session=lambda: backups.append(1), logger=logging.getLogger('test')))
        # 返回 None = 调用方按「session 已失效待重登」处理；只试一次，不进退避重试。
        self.assertIsNone(result)
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(backups), 1)

    def test_cancelled_download_propagates_without_retry_or_cleanup(self):
        from types import SimpleNamespace
        calls = []
        partial = self.root/'c_9.jpg'
        async def download(**kwargs):
            calls.append(1)
            partial.write_bytes(b'half')
            raise asyncio.CancelledError()
        with self.assertRaises(asyncio.CancelledError):
            asyncio.run(download_media_with_retry(
                SimpleNamespace(id=9,download_media=download),self.root/'c_9','c',
                {'retry_attempts':3,'retry_backoff_seconds':0},
                tmp_dir=self.root, limiter=SimpleNamespace(wait=AsyncMock()),
                logger=logging.getLogger('test')))
        # 停机取消必须原样上抛（§24 的优雅停机依赖这点）：不重试，也不把半成品当失败清掉。
        self.assertEqual(len(calls), 1)
        self.assertTrue(partial.exists())

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.library = self.root / 'library'
        self.library.mkdir()
        self.db = Database(self.root / 'collector.db')

    def tearDown(self):
        review.close_cached_connections()
        self.db.close()
        self.temp.cleanup()

    def insert(self):
        self.db.save_image_and_mark_processed(category='test', channel_key='c', channel_title='test',
            message_id=1, message_date=None, file_path='one.jpg', sha256='digest', phash=None,
            dhash=None, width=100, height=100, size_bytes=7, tags='manual', tag_sources={'manual':['manual']})
        (self.library / 'one.jpg').write_bytes(b'fixture')

    def test_database_failure_rolls_back_image_queue_and_message(self):
        self.db.conn.execute("CREATE TRIGGER fail_processed BEFORE INSERT ON processed BEGIN SELECT RAISE(ABORT,'test failure'); END")
        self.db.conn.commit()
        with self.assertRaises(sqlite3.IntegrityError):
            self.insert()
        for table in ('images', 'processed', 'image_ai_results', 'image_tag_sources'):
            self.assertEqual(self.db.conn.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0], 0)

    def test_crash_after_recycle_move_and_after_restore_move_recovers(self):
        self.insert()
        original, trash = review.paths(self.library, self.root, 1, 'one.jpg')
        with review.connect(self.root, self.db) as con:
            con.execute("INSERT INTO trash VALUES (1,'one.jpg','active','moving',100)")
        trash.parent.mkdir(parents=True)
        review.move_file(original, trash)  # Simulate power loss before status commit.
        review.maintain(self.db, self.library, self.root, now=200)
        self.assertEqual(self.db.get_image_full(1)['status'], 'trashed')
        with review.connect(self.root, self.db) as con:
            con.execute("UPDATE trash SET state='restoring' WHERE image_id=1")
        review.move_file(trash, original)
        review.maintain(self.db, self.library, self.root, now=201)
        self.assertEqual(self.db.get_image_full(1)['status'], 'active')
        self.assertEqual(original.read_bytes(), b'fixture')
        self.assertFalse(trash.exists())

    def test_restore_failure_retains_recoverable_original(self):
        self.insert()
        review.recycle(self.db, self.library, self.root, 1)
        with patch.object(review, 'move_file', side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                review.restore(self.db, self.library, self.root, 1)
        review.maintain(self.db, self.library, self.root)
        self.assertEqual(self.db.get_image_full(1)['status'], 'trashed')
        review.restore(self.db, self.library, self.root, 1)
        self.assertEqual((self.library/'one.jpg').read_bytes(), b'fixture')

    def test_backup_restore_drill_preserves_rows_without_changing_live_db(self):
        self.insert()
        result = validate(self.root, self.root/'backup')
        self.assertEqual(result['restore_drill'], 'passed')
        self.assertEqual(result['row_counts'], {'images':1, 'processed':1})
        self.assertIsNone(self.db.conn.execute("SELECT name FROM sqlite_master WHERE name='restore_probe'").fetchone())

    def test_temp_cleanup_does_not_delete_other_message_prefixes(self):
        for name in ('c_1','c_1.jpg','c_10.jpg','c_11.jpg','c2_1.jpg'):
            (self.root/name).touch()
        cleanup_message_temp(self.root, 'c', 1)
        self.assertFalse((self.root/'c_1.jpg').exists())
        self.assertFalse((self.root/'c_1').exists(), '无扩展名的半成品同样属于本条消息')
        for name in ('c_10.jpg','c_11.jpg','c2_1.jpg'):
            self.assertTrue((self.root/name).exists())

class MemoryMeasurementTests(unittest.TestCase):
    def test_anon_memory_uses_the_cgroup_v2_anon_counter(self):
        def read_text(path, *args, **kwargs):
            if path == Path('/sys/fs/cgroup/memory.stat'):
                return 'anon 734003200\nfile 268435456\n'
            raise OSError('not found')

        with patch('app.runtime_utils.Path.read_text', read_text):
            self.assertEqual(734003200, anon_memory_bytes())

    def test_anon_memory_stays_unknown_without_a_valid_counter(self):
        with patch('app.runtime_utils.Path.read_text', side_effect=OSError('not found')):
            self.assertIsNone(anon_memory_bytes())
        with patch('app.runtime_utils.Path.read_text', return_value='file 268435456\n'):
            self.assertIsNone(anon_memory_bytes())


class ResourcePolicyTests(unittest.TestCase):
    def test_pressure_wait_recovers_and_reports_reason(self):
        history = []
        jobs = {'test': {'state': 'running'}}
        with (
            patch('app.runtime_utils.working_memory_bytes', side_effect=[90, 20]),
            patch('app.runtime_utils.memory_limit_bytes', return_value=100),
            patch('app.model_runtime.release_all', return_value=True) as release,
            patch('asyncio.sleep', new_callable=AsyncMock),
        ):
            asyncio.run(wait_for_background_resources(
                'test', jobs=jobs, inflight=set(),
                persist=lambda: history.append(dict(jobs['test']))))
        release.assert_called_once()
        self.assertEqual([item['state'] for item in history], ['queued', 'running'])

    def test_wait_honours_cancel_without_touching_job_state(self):
        # 取消标志必须在算 reason 之前生效：停机时任务表不能再被写成 queued。
        jobs = {'test': {'state': 'running', 'detail': ''}}
        persist = []
        with (
            patch('app.runtime_utils.working_memory_bytes', return_value=99),
            patch('app.runtime_utils.memory_limit_bytes', return_value=100),
            patch('app.model_runtime.release_all', return_value=True),
        ):
            asyncio.run(wait_for_background_resources(
                'test', jobs=jobs, inflight=set(), persist=persist.append,
                cancelled=lambda: True))
        self.assertEqual([], persist)
        self.assertEqual(jobs['test']['state'], 'running')

    def test_ingestion_blocks_and_records_the_reason(self):
        inflight = {'@c_1'}
        jobs = {'other': {'state': 'running'}}
        seen = []

        def persist():
            seen.append(dict(jobs['other']))
            inflight.clear()            # 采集结束，第二轮就该放行

        ticks = {'n': 0}

        def cancelled():
            # 轮数上限：闸门分支被改坏（例如不再写任务表）时用例要判红，而不是把整轮门禁挂死。
            ticks['n'] += 1
            return ticks['n'] > 4

        with (
            patch('app.runtime_utils.working_memory_bytes', return_value=1),
            patch('app.runtime_utils.memory_limit_bytes', return_value=100),
            patch('app.model_runtime.release_all', return_value=True) as release,
            patch('asyncio.sleep', new_callable=AsyncMock),
        ):
            asyncio.run(wait_for_background_resources(
                'other', jobs=jobs, inflight=inflight, persist=persist, cancelled=cancelled))
        release.assert_called_once()
        # 被采集挡住 -> queued 且写明原因；放行后回到 running。缺了前者面板只会显示「在跑」却没动。
        self.assertEqual([(item['state'], item['detail']) for item in seen],
                         [('queued', '采集正在处理图片，后台任务稍后继续'), ('running', '正在执行')],
                         '闸门只等不记账 = 面板上看不出任务为什么停在排队')
    def test_pressure_and_ingestion_gate(self):
        self.assertTrue(background_block_reason(True, 1, 100))
        self.assertTrue(background_block_reason(False, 85, 100))
        self.assertFalse(background_block_reason(False, 84, 100))
        self.assertFalse(background_block_reason(False, None, None))

    def test_retention_protects_container_ids_and_unrelated_tags(self):
        images = [{'Repository':'tg-tgcollector','Tag':f'release-2026092{n}T120000','ID':str(n)} for n in range(1,7)]
        images += [{'Repository':'tg-tgcollector','Tag':'latest','ID':'1'},
                   {'Repository':'other','Tag':'release-20260920T120000','ID':'other'}]
        self.assertEqual(set(obsolete_tags(images, {'1'})),
                         {'tg-tgcollector:release-20260922T120000','tg-tgcollector:release-20260923T120000'})


class MainWiringTests(unittest.TestCase):
    """T-04 的另一半：函数搬进可导入模块之后，还得钉住 main.py 真的把状态接了进去。

    `app.main` 在 import 期就 `load_config()` + `ensure_dirs()`（批次 9 才拆），这三条只能是
    结构护栏：读 AST 找**真实调用节点和关键字参数**，所以 `pass  # download_media_with_retry(...)`
    这种「注释掉接线」会直接判红——文本正则会放过它，`test_scanner_is_not_vacuous` 就是这条反证。
    """

    MAIN = Path(__file__).parents[1] / 'app' / 'main.py'

    def calls(self, source, name):
        return [node for node in ast.walk(ast.parse(source))
                if isinstance(node, ast.Call) and ast.unparse(node.func) == name]

    def keywords(self, node):
        return {kw.arg: ast.unparse(kw.value) for kw in node.keywords if kw.arg}

    def test_main_injects_state_into_the_download_helper(self):
        source = self.MAIN.read_text(encoding='utf-8-sig')
        hits = [self.keywords(node) for node in self.calls(source, 'download_media_with_retry')]
        self.assertEqual(1, len(hits), 'main.py 的下载调用点数量变了，口径要重新核对')
        self.assertEqual({'tmp_dir': 'TMP_DIR', 'limiter': 'DOWNLOAD_LIMITER',
                          'backup_session': '_backup_duplicated_session', 'logger': 'log'}, hits[0],
                         '协作者没接进去 = 迁移只是换了个地方写死，测试仍然测不到生产行为')

    def test_main_passes_tmp_dir_to_temp_cleanup(self):
        source = self.MAIN.read_text(encoding='utf-8-sig')
        hits = [ast.unparse(node.args[0]) for node in self.calls(source, 'cleanup_message_temp') if node.args]
        self.assertEqual(['TMP_DIR'], hits,
                         'main.py 里清理临时文件必须显式给临时目录（模块级 TMP_DIR 已不再是隐式依赖）')

    def test_main_binds_the_resource_gate(self):
        source = self.MAIN.read_text(encoding='utf-8-sig')
        gate = 'runtime_utils.wait_for_background_resources'
        hits = [self.keywords(node) for node in self.calls(source, gate)]
        self.assertEqual(1, len(hits), '闸门调用点丢了或被复制，重任务会绕过内存/采集门禁')
        self.assertEqual({'cancelled': 'cancelled', 'jobs': 'BACKGROUND_JOBS',
                          'inflight': 'PROCESS_INFLIGHT', 'persist': '_persist_background_jobs'}, hits[0],
                         '闸门少了 in-flight 或任务表 = 采集期不再让路（等价于退回旧的空转判定）')

    def test_scanner_is_not_vacuous(self):
        commented = 'pass  # download_media_with_retry(message, tmp_base, channel_key, cfg)'
        self.assertEqual([], self.calls(commented, 'download_media_with_retry'))
        wired = 'await download_media_with_retry(m, b, c, cfg, tmp_dir=T, limiter=L)'
        hits = self.calls(wired, 'download_media_with_retry')
        self.assertEqual(1, len(hits))
        self.assertEqual({'tmp_dir': 'T', 'limiter': 'L'}, self.keywords(hits[0]))
        # 迁移的反证：main.py 里不该再留任何一份被迁对象的定义或副本。
        for gone in ('class SlotLimiter', 'def cleanup_message_temp',
                     'async def download_media_with_retry',
                     'def _ov_cache_props'):
            self.assertNotIn(gone, self.MAIN.read_text(encoding='utf-8-sig'))
