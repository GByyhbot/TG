import ast
import asyncio
import errno
import logging
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch, AsyncMock

from app.db import Database
from app import similar_review as review
from app.preflight import validate
from app.runtime_utils import background_block_reason
from app.release_images import obsolete_tags


class RecoveryTests(unittest.TestCase):
    def test_interrupted_download_cleans_only_own_partial_before_retry(self):
        tree = ast.parse((Path(__file__).parents[1]/'app/main.py').read_text(encoding='utf-8-sig'))
        nodes = [node for node in tree.body if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef))
                 and node.name in ('cleanup_message_temp','download_media_with_retry')]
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
        env = dict(asyncio=asyncio, TMP_DIR=self.root, safe_slug=str,
                   DOWNLOAD_LIMITER=SimpleNamespace(wait=AsyncMock()),
                   AuthKeyDuplicatedError=type('AuthError',(Exception,),{}), log=logging.getLogger('test'))
        exec(compile(ast.Module(body=nodes,type_ignores=[]),'main.py','exec'),env)
        result = asyncio.run(env['download_media_with_retry'](
            SimpleNamespace(id=1,download_media=download),self.root/'c_1','c',
            {'retry_attempts':2,'retry_backoff_seconds':0}))
        self.assertEqual(Path(result).read_bytes(), b'complete')
        self.assertEqual(unrelated.read_bytes(), b'other')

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
        tree = ast.parse((Path(__file__).parents[1]/'app/main.py').read_text(encoding='utf-8-sig'))
        fn = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name=='cleanup_message_temp')
        env = {'TMP_DIR':self.root, 'safe_slug':str}
        exec(compile(ast.Module(body=[fn],type_ignores=[]),'main.py','exec'),env)
        for name in ('c_1','c_1.jpg','c_10.jpg','c_11.jpg','c2_1.jpg'):
            (self.root/name).touch()
        env['cleanup_message_temp']('c',1)
        self.assertFalse((self.root/'c_1.jpg').exists())
        for name in ('c_10.jpg','c_11.jpg','c2_1.jpg'):
            self.assertTrue((self.root/name).exists())


class ResourcePolicyTests(unittest.TestCase):
    def test_pressure_wait_recovers_and_reports_reason(self):
        tree = ast.parse((Path(__file__).parents[1]/'app/main.py').read_text(encoding='utf-8-sig'))
        fn = next(node for node in tree.body if isinstance(node,ast.AsyncFunctionDef)
                  and node.name=='wait_for_background_resources')
        history = []
        jobs = {'test':{'state':'running'}}
        env = dict(__name__='app.main', __package__='app', asyncio=asyncio, PROCESS_INFLIGHT=set(), BACKGROUND_JOBS=jobs,
                   _persist_background_jobs=lambda:history.append(dict(jobs['test'])))
        exec(compile(ast.Module(body=[fn],type_ignores=[]),'main.py','exec'),env)
        with patch('app.runtime_utils.working_memory_bytes',side_effect=[90,20]), \
             patch('app.runtime_utils.memory_limit_bytes',return_value=100), \
             patch('app.model_runtime.release_all',return_value=True) as release, \
             patch('asyncio.sleep',new_callable=AsyncMock):
            asyncio.run(env['wait_for_background_resources']('test'))
        release.assert_called_once()
        self.assertEqual([item['state'] for item in history], ['queued','running'])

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
