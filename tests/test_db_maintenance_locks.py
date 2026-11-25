# -*- coding: utf-8 -*-
"""M-22：备份/检查点/临时连接的锁与 PRAGMA 一致性。

- `backup_to` 原先不持 `_lock`：SQLite 的在线备份在与写事务并发时会「自动重来」，
  采集持续写入时备份可能反复重启，既拿不到一致快照也拖长维护窗口。
- `bulk_set_hashes` 自建连接只给了 `timeout=30`，cache_size/journal_mode 回到默认值。
- `checkpoint`/`optimize` 在 async 函数里直接调用会卡事件循环（WAL 推盘可达数百 ms）。
"""
import ast
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import app.db as db_module
from app.db import Database

APP_DIR = Path(__file__).resolve().parents[1] / 'app'


class _ConnSpy:
    """包一层真连接，记录它执行过的 SQL。"""

    def __init__(self, conn):
        self.conn = conn
        self.statements = []

    def execute(self, sql, *args):
        self.statements.append(sql)
        return self.conn.execute(sql, *args)

    def executemany(self, sql, seq):
        self.statements.append(sql)
        return self.conn.executemany(sql, seq)

    def commit(self):
        return self.conn.commit()

    def close(self):
        return self.conn.close()

    def __getattr__(self, name):
        return getattr(self.conn, name)


class DatabaseLockCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / 'collector.db')
        for index in range(1, 60):
            self.db.mark_processed('ch', index, 'saved', '')

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def _blocked_while_lock_held(self, call):
        """持锁后在别的线程跑 call：拿到锁之前必须一直阻塞。"""
        done = threading.Event()
        error = []

        def runner():
            try:
                call()
            except BaseException as exc:  # pragma: no cover - 只在失败时出现
                error.append(exc)
            finally:
                done.set()

        acquired = self.db._lock.acquire()
        self.assertTrue(acquired)
        thread = threading.Thread(target=runner, daemon=True)
        thread.start()
        try:
            blocked = not done.wait(0.3)
        finally:
            self.db._lock.release()
        thread.join(5)
        return blocked, error


class BackupLockTests(DatabaseLockCase):
    def test_backup_to_waits_for_the_write_lock(self):
        target = Path(self.temp.name) / 'backup' / 'copy.db'
        blocked, error = self._blocked_while_lock_held(lambda: self.db.backup_to(target))
        self.assertTrue(blocked, '写者持锁期间 backup_to 必须排队，而不是并发开备份')
        self.assertEqual(error, [])
        self.assertTrue(target.is_file(), '锁释放后备份照常完成')

    def test_backup_produces_a_readable_snapshot(self):
        target = Path(self.temp.name) / 'snapshot.db'
        self.db.backup_to(target)
        conn = sqlite3.connect(target)
        try:
            count = conn.execute('SELECT COUNT(*) FROM processed').fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(count, 59)

    def test_nested_lock_does_not_deadlock(self):
        # backup_to 复用同一把可重入锁：维护窗口里 checkpoint→backup 顺序调用不能自锁
        target = Path(self.temp.name) / 'nested.db'
        with self.db._lock:
            self.db.checkpoint('PASSIVE')
            self.db.backup_to(target)
        self.assertTrue(target.is_file())


class CheckpointTests(DatabaseLockCase):
    def test_checkpoint_waits_for_the_write_lock(self):
        blocked, error = self._blocked_while_lock_held(lambda: self.db.checkpoint('TRUNCATE'))
        self.assertTrue(blocked)
        self.assertEqual(error, [])

    def test_optimize_waits_for_the_write_lock(self):
        blocked, error = self._blocked_while_lock_held(self.db.optimize)
        self.assertTrue(blocked)
        self.assertEqual(error, [])

    def test_mode_is_whitelisted_case_insensitive(self):
        self.db.checkpoint()               # 默认 PASSIVE
        self.db.checkpoint('truncate')     # 小写也接受
        self.db.checkpoint('FULL')
        for bad in ('; DROP TABLE images', 'RESET', 'passive; PRAGMA journal_mode'):
            with self.subTest(mode=bad):
                with self.assertRaises(ValueError):
                    self.db.checkpoint(bad)
        # 传入非法模式绝不能把语句打到连接上
        self.db.conn.execute('SELECT COUNT(*) FROM images')

    def test_wal_size_is_an_int(self):
        self.assertIsInstance(self.db.wal_size_bytes(), int)


class BulkSetHashesConnTests(DatabaseLockCase):
    def test_temporary_connection_gets_the_shared_pragmas(self):
        spies = []
        real_connect = sqlite3.connect

        def spy_connect(*args, **kwargs):
            spy = _ConnSpy(real_connect(*args, **kwargs))
            spies.append(spy)
            return spy

        with mock.patch.object(db_module.sqlite3, 'connect', spy_connect):
            self.db.bulk_set_hashes([(1, 'aa', 'bb')])

        self.assertEqual(len(spies), 1, 'bulk_set_hashes 应当只开一根临时连接')
        executed = ' '.join(spies[0].statements)
        self.assertIn('busy_timeout', executed)
        self.assertIn('cache_size', executed)
        self.assertIn('journal_mode', executed)
        self.assertIn('UPDATE images', executed)

    def test_control_connection_without_configure_conn_would_miss_them(self):
        # 非空转对照：裸 sqlite3.connect 只带 timeout，不会下发任何 PRAGMA
        conn = sqlite3.connect(Path(self.temp.name) / 'collector.db', timeout=30)
        spy = _ConnSpy(conn)
        spy.executemany('UPDATE images SET phash=? WHERE id=?', [('zz', 1)])
        spy.commit()
        spy.close()
        self.assertNotIn('cache_size', ' '.join(spy.statements))


class NoLoopBlockingMaintenanceTests(unittest.TestCase):
    """棘轮：async 函数里不得再直接调用 DB.checkpoint()/optimize()。"""

    def _offenders(self, source):
        tree = ast.parse(source)
        offenders = []

        def walk_body(node):
            # 只看在 async 函数体里直接写的语句；嵌套定义的 sync 子函数
            # （如 _rebuild，整体跑在 to_thread 里）不算，否则是误报。
            for child in ast.iter_child_nodes(node):
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    continue
                for inner in ast.walk(child):
                    func = inner.func if isinstance(inner, ast.Call) else None
                    if isinstance(func, ast.Attribute) and func.attr in ('checkpoint', 'optimize'):
                        offenders.append(f'{node.name}:{inner.lineno}')

        for node in ast.walk(tree):
            if isinstance(node, ast.AsyncFunctionDef):
                walk_body(node)
        return offenders

    def test_main_async_paths_use_to_thread(self):
        source = (APP_DIR / 'main.py').read_text(encoding='utf-8-sig')
        self.assertEqual(self._offenders(source), [],
                         'async 路径上的 checkpoint/optimize 必须包在 asyncio.to_thread 里')

    def test_scanner_is_not_vacuous(self):
        synthetic = (
            'import asyncio\n\n\nasync def f():\n'
            '    DB.checkpoint()\n'
            '    DB.optimize()\n\n\nasync def g():\n'
            '    def worker():\n'
            '        DB.checkpoint()\n'
            '    await asyncio.to_thread(worker)\n'
            '    await asyncio.to_thread(DB.checkpoint, "TRUNCATE")\n'
        )
        # f 的两处直接调用被抓到；g 里线程函数内与 to_thread 传参都不算
        self.assertEqual(len(self._offenders(synthetic)), 2)


if __name__ == '__main__':
    unittest.main()
