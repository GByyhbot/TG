import ast
import asyncio
import logging
import gc
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from datetime import datetime, timezone, timedelta

from app.common import local_stamp, to_utc_db, utc_now

from app.db import Database
from app.phash import similar_hash_pairs


class LogicAuditTests(unittest.TestCase):
    def test_thumbnail_locks_are_shared_while_used_and_reclaimed_afterward(self):
        from app import thumbs
        key = str(self.root / 'lock-test.webp')
        first = thumbs._gen_lock_for(key)
        self.assertIs(first, thumbs._gen_lock_for(key))
        del first
        gc.collect()
        self.assertNotIn(key, thumbs._gen_locks)

    def test_thumbnail_scan_bounds_pending_work_and_preserves_counts(self):
        from app import thumbs
        for i in range(11):
            (self.root / f'{i}.jpg').touch()
        sizes = []
        class Pool:
            def __init__(self, **kwargs): pass
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def map(self, fn, items):
                items = list(items)
                sizes.append(len(items))
                return map(fn, items)
        with patch.object(thumbs, 'ThreadPoolExecutor', Pool), \
             patch.object(thumbs, '_scan_worker', side_effect=lambda lib, dst, rel, edge, repair: (rel, True)):
            result = thumbs.scan_for_thumbnails(self.root, self.root / 'thumbs', workers=2)
        self.assertEqual(result, (11, 0, 11))
        self.assertLessEqual(max(sizes), 4)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = Database(self.root / 'db.sqlite')

    def tearDown(self):
        from app import similar_review as _review
        _review.close_cached_connections()
        self.db.close()
        self.temp.cleanup()

    def insert(self, number=1, phash='0000000000000000', dhash='ffffffffffffffff'):
        self.db.save_image_and_mark_processed(
            category='test', channel_key='channel', channel_title='test', message_id=number,
            message_date=None, file_path=f'{number}.jpg', sha256=f'sha-{number}',
            phash=phash, dhash=dhash, width=100, height=100, size_bytes=100)
        return self.db.conn.execute('SELECT id FROM images WHERE message_id=?', (number,)).fetchone()[0]

    def test_two_hashes_must_match_same_image(self):
        self.insert()
        self.insert(2, phash='ffffffffffffffff', dhash='0000000000000000')
        self.assertFalse(self.db.hashes_match('0000000000000000', '0000000000000000', 12, 12))
        self.assertTrue(self.db.hashes_match('0000000000000000', 'ffffffffffffffff', 0, 0))

    def test_deleted_hashes_survive_record_removal(self):
        image_id = self.insert()
        self.db.delete_image_record(image_id)
        self.db.delete_image_record(image_id)
        self.assertTrue(self.db.sha_exists('sha-1'))
        self.assertTrue(self.db.hashes_match('0000000000000000', 'ffffffffffffffff', 12, 12))
        self.assertEqual(self.db.conn.execute('SELECT count(*) FROM deleted_hashes').fetchone()[0], 1)

    def _set_status(self, image_id, status):
        self.db.conn.execute("UPDATE images SET status=? WHERE id=?", (status, image_id))
        self.db.conn.commit()

    def test_maintenance_cannot_requeue_intentionally_removed_image(self):
        image_id = self.insert()
        self._set_status(image_id, 'duplicate_similar')
        self.assertFalse(self.db.mark_image_missing(image_id, 'channel', 1))
        self.assertTrue(self.db.is_processed('channel', 1))
        self.assertTrue(self.db.sha_exists('sha-1'))

    def test_cleanup_pages_past_failed_records_and_excludes_inactive(self):
        first = self.insert()
        second = self.insert(2)
        third = self.insert(3)
        self._set_status(second, 'duplicate_similar')
        rows = self.db.cleanup_candidates('2999-01-01', after_id=first)
        self.assertEqual([r['id'] for r in rows], [third])

    def test_similarity_boundary_matches_bruteforce(self):
        import random
        rng = random.Random(32)
        records = []
        for i in range(50):
            p, d = rng.getrandbits(64), rng.getrandbits(64)
            records.extend([
                {'id': 2*i+1, 'phash': f'{p:016x}', 'dhash': f'{d:016x}'},
                {'id': 2*i+2, 'phash': f'{p ^ 4095:016x}', 'dhash': f'{d ^ 4095:016x}'},
            ])
        expected = []
        for i, left in enumerate(records):
            for right in records[i+1:]:
                if all((int(left[k],16)^int(right[k],16)).bit_count()<=12 for k in ('phash','dhash')):
                    expected.append((left['id'],right['id']))
        self.assertEqual(similar_hash_pairs(records,12,12)[0], expected)

    def test_failed_junk_delete_preserves_row_and_returns_failure(self):
        from app.junk_detect import delete_junk_items
        image_id = self.insert()
        (self.root / '1.jpg').write_bytes(b'fixture')
        with patch('app.similar_review.os.replace', side_effect=PermissionError('busy')):
            count, failures = delete_junk_items(self.db, self.root, self.root, [image_id])
        self.assertEqual(count, 0)
        self.assertEqual(len(failures), 1)
        self.assertIsNotNone(self.db.get_image_full(image_id))

    def test_cleanup_failure_terminates(self):
        # Compile the real coroutine without importing main's Telegram startup globals.
        tree = ast.parse((Path(__file__).parents[1]/'app/main.py').read_text(encoding='utf-8-sig'))
        fn = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name=='run_cleanup')
        env = dict(DB=self.db, CFG={'cleanup': {'enabled': True}}, LIBRARY_DIR=self.root,
                   DATA_DIR=self.root, datetime=datetime, timezone=timezone, timedelta=timedelta,
                   local_stamp=local_stamp, to_utc_db=to_utc_db, utc_now=utc_now,
                   asyncio=asyncio, log=logging.getLogger('test'), NOTIFIER=None, format_size=str)
        exec(compile(ast.Module(body=[fn], type_ignores=[]), 'main.py', 'exec'), env)
        self.insert()
        self.db.conn.execute("UPDATE images SET created_at='2000-01-01'")
        self.db.conn.commit()
        (self.root/'1.jpg').write_bytes(b'fixture')
        with patch.object(Path,'unlink', side_effect=PermissionError('busy')):
            result = asyncio.run(asyncio.wait_for(env['run_cleanup'](), timeout=2))
        self.assertEqual(result['failed'], 1)
        self.assertEqual(result['deleted'], 0)

    def test_repeated_background_submission_shares_one_task(self):
        tree = ast.parse((Path(__file__).parents[1]/'app/main.py').read_text(encoding='utf-8-sig'))
        fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name=='start_background')
        async def scenario():
            from app.shutdown import ShutdownGate
            async def ready(label, cancelled=lambda: False): pass
            env = dict(asyncio=asyncio, NAMED_TASKS={}, DYNAMIC_TASKS=set(), BACKGROUND_JOBS={}, CANCEL_HOOKS={},
                       HEAVY_TASK_LOCK=asyncio.Lock(), _persist_background_jobs=lambda: None,
                       datetime=datetime, local_stamp=local_stamp, NOTIFIER=None,
                       log=logging.getLogger('test'), wait_for_background_resources=ready,
                       SHUTDOWN_GATE=ShutdownGate())
            exec(compile(ast.Module(body=[fn], type_ignores=[]), 'main.py', 'exec'), env)
            calls = []
            async def work():
                calls.append(1)
                await asyncio.sleep(0)
            first = env['start_background'](work(), 'same', heavy=True)
            second = env['start_background'](work(), 'same', heavy=True)
            self.assertIs(first, second)
            await first
            self.assertEqual(calls, [1])
        asyncio.run(scenario())

    def test_thumbnail_write_failure_does_not_publish_partial_file(self):
        from PIL import Image
        from app.thumbs import ensure_thumbnail
        source = self.root / 'source.png'
        target = self.root / 'target.webp'
        Image.new('RGB', (20, 20)).save(source)
        def fail_save(image, path, *args, **kwargs):
            Path(path).write_bytes(b'partial')
            raise OSError('disk full')
        with patch.object(Image.Image, 'save', fail_save):
            self.assertIsNone(ensure_thumbnail(source, target))
        self.assertFalse(target.exists())
        self.assertEqual(list(self.root.glob('.thumb-*')), [])
