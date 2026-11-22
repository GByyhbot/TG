# -*- coding: utf-8 -*-
"""批一（热路径止血 + 可观测）护栏：C8 / G9 / C12。"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.db import Database
from app import similar_review as review


class CacheSizeTests(unittest.TestCase):
    """C8：主连接不被 SCHEMA 降回 1 MiB（曾为 −1024）。"""

    def test_main_connection_cache_size_is_8mib(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / 'collector.db')
            try:
                page_cache = db.conn.execute('PRAGMA cache_size').fetchone()[0]
                self.assertEqual(page_cache, -8192)
            finally:
                db.close()

    def test_schema_has_no_1mib_pragma(self):
        from app.db import SCHEMA_TABLES
        self.assertNotIn('cache_size=-1024', SCHEMA_TABLES)


class InferenceFallbackObservabilityTests(unittest.TestCase):
    """G9：GPU 回退计数 + 最近一次回退时间入 backend_info（随快照/管理台可见）。"""

    def test_gpu_fail_increments_counter_and_timestamp(self):
        from app import model_runtime
        with patch.object(model_runtime, '_GPU_STATE', {"cooldown_until": 0.0, "last_error": "",
                                                        "fallback_count": 0, "last_fallback_at": ""}):
            model_runtime._gpu_fail('测试故障 A')
            model_runtime._gpu_fail('测试故障 B')
            info = model_runtime.backend_info()
            self.assertEqual(info['fallback_count'], 2)
            self.assertTrue(info['last_fallback_at'])
            self.assertIn('测试故障 B', info['last_error'] if 'last_error' in info else model_runtime._GPU_STATE['last_error'])

    def test_console_card_shows_fallback_count(self):
        from app.admin import render_page
        page = render_page('token', status={
            'healthy': True, 'inference_backend': 'ort-cpu',
            'inference_fallback_count': 3, 'inference_last_fallback': '2026-11-22 01:00:00',
        })
        self.assertIn('GPU 回退 3 次 · CLIP·NudeNet · OCR：CPU', page)
        self.assertIn('最近 2026-11-22 01:00:00', page)
        self.assertIn('title="GPU 回退 3 次，最近 2026-11-22 01:00:00', page)

    def test_console_card_plain_when_no_fallback(self):
        from app.admin import render_page
        page = render_page('token', status={'healthy': True, 'inference_backend': 'ov-gpu'})
        self.assertNotIn('GPU 回退', page)


class SimilarReviewConnectionReuseTests(unittest.TestCase):
    """C12：按路径复用连接，DDL 每连接一次，不再每次新建连接。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        review.close_cached_connections()

    def tearDown(self):
        review.close_cached_connections()
        self.tmp.cleanup()

    def test_connection_reused_across_calls(self):
        with review.connect(self.root) as con1:
            pass
        con_before = review._CONN_CACHE[str(self.root / 'collector.db')]
        with review.connect(self.root) as con2:
            pass
        self.assertIs(review._CONN_CACHE[str(self.root / 'collector.db')], con_before)
        self.assertIs(con1, con2)

    def test_ddl_runs_once_per_connection(self):
        import sqlite3
        calls = {'ddl': 0}
        real_connect = sqlite3.connect

        class CountingConn:
            def __init__(self, con):
                self._con = con

            def executescript(self, script):
                calls['ddl'] += 1
                return self._con.executescript(script)

            def __getattr__(self, name):
                return getattr(self._con, name)

            def __enter__(self):
                self._con.__enter__()
                return self

            def __exit__(self, *exc):
                return self._con.__exit__(*exc)

        def fake_connect(*a, **k):
            return CountingConn(real_connect(*a, **k))

        with patch('app.similar_review.sqlite3.connect', fake_connect):
            review.close_cached_connections()
            with review.connect(self.root):
                pass
            self.assertEqual(calls['ddl'], 1, '首次连接应执行一次 DDL')
            with review.connect(self.root):
                pass
        self.assertEqual(calls['ddl'], 1, '连接复用后不得再执行 DDL')

    def test_data_persists_across_reused_connection(self):
        review.save_candidates(self.root, [(7, 8, 4, 4)])
        with review.connect(self.root) as con:
            row = con.execute("SELECT drop_id, keep_id FROM candidates WHERE drop_id=7").fetchone()
        self.assertEqual((row['drop_id'], row['keep_id']), (7, 8))


if __name__ == '__main__':
    unittest.main()
