# -*- coding: utf-8 -*-
"""M-19：processed 记账行的周期裁剪（批次 5）。

processed 每条 Telegram 消息一行、原先永不清理（cleanup 只动 images），表随采集
量无界增长，stats() 的 COUNT(*) 与 today_summary() 的范围扫描成本线性上升。
本模块用真实 Database（临时库文件、真实 DDL 与索引）锁定裁剪语义：
终态行按短窗口、error 行按长窗口、边界行保留、非终态不动、分批删不出现
半删状态，且 images / deleted_hashes 不受牵连。
"""
import ast
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

from app.common import to_utc_db, utc_now
from app.db import Database


BASE = utc_now()


class _RecordingConn:
    """透明代理：记录每条 SQL，供「DELETE 必须带 LIMIT」这类形状断言使用。"""

    def __init__(self, real):
        self._real = real
        self.statements = []

    def execute(self, sql, params=()):
        self.statements.append((sql, tuple(params)))
        return self._real.execute(sql, params)

    def __getattr__(self, name):
        return getattr(self._real, name)

    def __enter__(self):
        self._real.__enter__()
        return self

    def __exit__(self, *exc):
        return self._real.__exit__(*exc)


class ProcessedPruneTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / 'collector.db')
        self.conn = self.db.conn

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def seed(self, rows):
        """rows: [(message_id, status, age_days)]；created_at 显式回拨到目标日龄。"""
        with self.conn:
            for message_id, status, age_days in rows:
                self.conn.execute(
                    "INSERT INTO processed(channel_key,message_id,status,reason,created_at) "
                    "VALUES(?,?,?,?,?)",
                    ('ch', message_id, status, 'r', to_utc_db(BASE - timedelta(days=age_days))),
                )

    def snapshot(self):
        return {row['message_id']: row['status'] for row in
                self.conn.execute("SELECT message_id,status FROM processed")}

    # ── 窗口切分 ──
    def test_terminal_and_error_use_separate_windows(self):
        self.seed([(1, 'saved', 100), (2, 'duplicate', 100), (3, 'error', 100),
                   (4, 'skipped', 10), (5, 'error', 10)])
        deleted = self.db.prune_processed(keep_days=90, error_keep_days=180, now=BASE)
        self.assertEqual(deleted, {'terminal': 2, 'error': 0})
        self.assertEqual(self.snapshot(), {3: 'error', 4: 'skipped', 5: 'error'})

    def test_error_rows_prune_on_their_own_longer_window(self):
        self.seed([(1, 'error', 200), (2, 'error', 100), (3, 'saved', 200)])
        deleted = self.db.prune_processed(keep_days=90, error_keep_days=180, now=BASE)
        self.assertEqual(deleted, {'terminal': 1, 'error': 1})
        self.assertEqual(self.snapshot(), {2: 'error'})

    def test_boundary_row_is_kept(self):
        """恰好落在窗口边界的行必须留下（比较用 `<`，不是 `<=`）。"""
        self.seed([(1, 'saved', 90), (2, 'error', 180)])
        deleted = self.db.prune_processed(keep_days=90, error_keep_days=180, now=BASE)
        self.assertEqual(deleted, {'terminal': 0, 'error': 0})
        self.assertEqual(self.snapshot(), {1: 'saved', 2: 'error'})

    def test_non_terminal_status_never_pruned(self):
        """downloaded 是下载中断的在途记账、queued 是待办，都不能按时间删。"""
        self.seed([(1, 'downloaded', 400), (2, 'queued', 400), (3, 'saved', 400)])
        deleted = self.db.prune_processed(keep_days=30, error_keep_days=30, now=BASE)
        self.assertEqual(deleted, {'terminal': 1, 'error': 0})
        self.assertEqual(self.snapshot(), {1: 'downloaded', 2: 'queued'})

    def test_upsert_refreshes_created_at_so_latest_state_survives(self):
        """同一消息重复标记会把 created_at 推到当下，因此「保留最新状态」是免费的。"""
        self.db.mark_processed('ch', 1, 'error')
        old = self.conn.execute(
            "SELECT created_at FROM processed WHERE message_id=1").fetchone()['created_at']
        self.db.mark_processed('ch', 1, 'saved')
        new = self.conn.execute(
            "SELECT created_at FROM processed WHERE message_id=1").fetchone()['created_at']
        self.assertGreaterEqual(new, old)
        self.assertEqual(self.db.prune_processed(keep_days=90, error_keep_days=180, now=BASE),
                         {'terminal': 0, 'error': 0})
        self.assertEqual(self.snapshot(), {1: 'saved'})

    # ── 开关与默认值 ──
    def test_zero_window_disables_that_group(self):
        self.seed([(1, 'saved', 999), (2, 'error', 999)])
        self.assertEqual(self.db.prune_processed(keep_days=0, error_keep_days=0, now=BASE), {})
        self.assertEqual(self.snapshot(), {1: 'saved', 2: 'error'})
        deleted = self.db.prune_processed(keep_days=0, error_keep_days=180, now=BASE)
        # 关闭的组不出现在返回值里：调用方读到的都是真发生过的删除
        self.assertEqual(deleted, {'error': 1})
        self.assertEqual(self.snapshot(), {1: 'saved'})

    def test_defaults_match_documented_windows(self):
        self.assertEqual(self.db.DEFAULT_PROCESSED_KEEP_DAYS, 90)
        self.assertEqual(self.db.DEFAULT_PROCESSED_ERROR_KEEP_DAYS, 180)
        self.seed([(1, 'saved', 91), (2, 'error', 179)])
        deleted = self.db.prune_processed(now=BASE)
        self.assertEqual(deleted, {'terminal': 1, 'error': 0})
        self.assertEqual(self.snapshot(), {2: 'error'})

    # ── 批量删除 ──
    def test_batched_delete_drains_every_expired_row(self):
        batch = Database._PRUNE_BATCH
        self.seed([(i, 'saved', 400) for i in range(1, batch + 3)])
        self.seed([(100000 + i, 'error', 900) for i in range(1, 3)])
        deleted = self.db.prune_processed(keep_days=90, error_keep_days=180, now=BASE)
        self.assertEqual(deleted, {'terminal': batch + 2, 'error': 2})
        self.assertEqual(self.conn.execute("SELECT COUNT(*) c FROM processed").fetchone()['c'], 0)

    def test_every_delete_is_capped_by_limit(self):
        batch = Database._PRUNE_BATCH
        self.seed([(i, 'saved', 400) for i in range(1, batch + 5)])
        recorder = _RecordingConn(self.conn)
        self.db.conn = recorder
        try:
            deleted = self.db.prune_processed(keep_days=90, error_keep_days=180, now=BASE)
        finally:
            self.db.conn = recorder._real
        self.assertEqual(deleted, {'terminal': batch + 4, 'error': 0})
        deletes = [(sql, params) for sql, params in recorder.statements
                   if 'status IN (' in sql]  # 只看终态组，error 组另有自己的批
        # 一批满 + 一批余量 + 一批空（据此终止循环）
        self.assertEqual(len(deletes), 3, f'DELETE 次数应为 3，实际 {len(deletes)}')
        for sql, params in deletes:
            self.assertIn('LIMIT', sql.upper())
            self.assertEqual(params[-1], batch)
        self.assertEqual([self.conn.execute(
            "SELECT COUNT(*) c FROM processed WHERE status='saved'").fetchone()['c'] for _ in (0, 1)],
            [0, 0], '批间不得出现半删残留')

    def test_delete_targets_the_existing_index(self):
        """裁剪走 (status, created_at) 复合索引；退化成全表扫就是「跑不动」。"""
        self.seed([(i, 'saved', 400) for i in range(1, 40)])
        plan = "\n".join(r[3] for r in self.conn.execute(
            "EXPLAIN QUERY PLAN DELETE FROM processed "
            "WHERE status IN ('saved','duplicate','skipped') AND created_at < ?",
            (to_utc_db(BASE - timedelta(days=90)),),
        ).fetchall())
        self.assertIn('idx_processed_status_created_at', plan, plan)

    # ── 隔离性 ──
    def test_images_and_deleted_hashes_untouched(self):
        with self.conn:
            self.conn.execute(
                "INSERT INTO images(category,channel_key,message_id,file_path,sha256) "
                "VALUES('c','ch',1,'a.jpg','aa')")
            self.conn.execute("INSERT INTO deleted_hashes(sha256) VALUES('bb')")
        self.seed([(1, 'saved', 999), (2, 'error', 999)])
        self.db.prune_processed(keep_days=30, error_keep_days=30, now=BASE)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) c FROM images").fetchone()['c'], 1)
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) c FROM deleted_hashes").fetchone()['c'], 1)

    def test_empty_table_returns_zero_counts(self):
        """空表不得抛异常，也不得虚报删除数。"""
        self.assertEqual(self.db.prune_processed(keep_days=1, error_keep_days=1, now=BASE),
                         {'terminal': 0, 'error': 0})


class ProcessedPruneWiringTests(unittest.TestCase):
    """接线护栏：维护窗口必须以线程方式调用裁剪（同步 DELETE 不能压在事件循环上），
    配置项必须进 load_config 的数值白名单，否则一个字符串会让整轮维护直接崩。"""

    ROOT = Path(__file__).resolve().parents[1]

    def _maintenance_fn(self):
        tree = ast.parse((self.ROOT / 'app' / 'main.py').read_text(encoding='utf-8-sig'))
        return next(n for n in tree.body
                    if isinstance(n, ast.AsyncFunctionDef) and n.name == 'run_database_maintenance')

    def test_maintenance_offloads_prune_to_thread(self):
        fn = self._maintenance_fn()
        prune, backup = None, None
        for node in ast.walk(fn):
            if not (isinstance(node, ast.Call) and getattr(node.func, 'attr', '') == 'to_thread'):
                continue
            target = node.args[0] if node.args else None
            name = getattr(target, 'attr', '')
            if name == 'prune_processed':
                prune = node
            elif name == 'backup_to':
                backup = node
        self.assertIsNotNone(prune, 'prune_processed 必须经 asyncio.to_thread 调用')
        self.assertIsNotNone(backup, '用例前提丢失：backup_to 调用点变了')
        # 顺序护栏：先裁剪再备份，维护产物（backup）才跟着变小
        self.assertLess(prune.lineno, backup.lineno)

    def test_config_knobs_are_validated(self):
        src = (self.ROOT / 'app' / 'common.py').read_text(encoding='utf-8-sig')
        self.assertIn("'maintenance', 'processed_keep_days'", src)
        self.assertIn("'maintenance', 'processed_error_keep_days'", src)

    def test_knobs_documented_in_example_config(self):
        text = (self.ROOT / 'config.example.yaml').read_text(encoding='utf-8')
        self.assertIn('processed_keep_days:', text)
        self.assertIn('processed_error_keep_days:', text)


if __name__ == '__main__':
    unittest.main()
