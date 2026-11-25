# -*- coding: utf-8 -*-
"""M-31 回收站写路径 / M-30 垃圾图决策先行。

M-31：回收站模块此前用自己的连接直接 `UPDATE images SET status=...`，绕开
`Database._lock`；maintain() 里裸 `target.unlink()` 一次失败即中止整轮维护；
_CONN_CACHE 的写连接没有关闭钩子。
M-30：`delete_junk_items` 先移文件后写决策，中间失败会留下「文件在回收站、
决策仍 pending」的悬空态，管理页再点删除又被 recycle 的状态校验挡住。
"""
import ast
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app import junk_detect
from app import similar_review as review
from app.db import Database

SRC = (Path(__file__).resolve().parents[1] / 'app' / 'similar_review.py').read_text(encoding='utf-8-sig')
TREE = ast.parse(SRC)


def _fn(name):
    for node in ast.walk(TREE):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError(f'similar_review.py 缺少 {name}')


class WritePathRatchetTests(unittest.TestCase):
    def test_module_has_no_direct_images_update(self):
        # 字面量数为 0 才算口径收敛：只要还有一处，Database._lock 就仍被旁路
        hits = [n.value for n in ast.walk(TREE)
                if isinstance(n, ast.Constant) and isinstance(n.value, str)
                and 'UPDATE images' in n.value.upper()]
        self.assertEqual(hits, [], f'M-31：仍有直改 images 的 SQL：{hits}')

    def test_close_hook_registered(self):
        found = any(
            isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and n.func.attr == 'register' and isinstance(n.func.value, ast.Name)
            and n.func.value.id == 'atexit' and n.args
            and getattr(n.args[0], 'id', '') == 'close_cached_connections'
            for n in ast.walk(TREE))
        self.assertTrue(found, 'M-31：未注册 atexit.register(close_cached_connections)')

    def test_maintain_guarded_per_unlink(self):
        fn = _fn('maintain')

        def has_unlink(nodes):
            return any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                       and n.func.attr == 'unlink' for node in nodes for n in ast.walk(node))

        guarded = [t for t in ast.walk(fn)
                   if isinstance(t, ast.Try) and t.handlers and has_unlink(t.body)]
        self.assertTrue(guarded, 'M-31：maintain 内 unlink 仍未逐行兜底')
        self.assertTrue(any(any(_handler_is_oserror(h) for h in t.handlers) for t in guarded),
                        'M-31：unlink 兜底未接 OSError')
        self.assertTrue(any(any(isinstance(n, ast.Continue)
                                for h in t.handlers for n in ast.walk(h)) for t in guarded),
                        'M-31：失败后未 continue，整轮仍会被中断')


def _handler_is_oserror(handler):
    if handler.type is None:
        return False
    names = set()
    for node in ast.walk(handler.type):
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
    return bool(names & {'OSError', 'PermissionError', 'FileNotFoundError'})


class _TempRepo(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db = Database(self.root / 'collector.db')
        for n in (1, 2):
            self.db.save_image_and_mark_processed(
                category='test', channel_key='c', channel_title='c', message_id=n,
                message_date=None, file_path=f'{n}.jpg', sha256=str(n),
                phash='0000000000000000', dhash=None, width=1, height=1, size_bytes=1)
            (self.root / f'{n}.jpg').write_bytes(b'original')

    def tearDown(self):
        review.close_cached_connections()
        self.db.close()
        self.tmp.cleanup()

    def _trash_state(self, image_id):
        with review.connect(self.root, self.db) as con:
            row = con.execute('SELECT state FROM trash WHERE image_id=?',
                              (image_id,)).fetchone()
        return row['state'] if row else None


class ImagesStatusThroughDatabaseTests(_TempRepo):
    def test_recycle_writes_status_via_database(self):
        calls = []
        real = Database.set_image_status

        def spy(self, image_id, status, expect=None):
            calls.append((int(image_id), status))
            return real(self, image_id, status, expect)

        with mock.patch.object(Database, 'set_image_status', spy):
            review.recycle(self.db, self.root, self.root, 1)
        self.assertIn((1, 'trashed'), calls, 'M-31：recycle 未经 Database 写 images.status')
        self.assertEqual(self.db.get_image_full(1)['status'], 'trashed')

    def test_maintain_reconcile_writes_status_via_database(self):
        review.recycle(self.db, self.root, self.root, 1)
        self.db.conn.execute("UPDATE images SET status='active' WHERE id=1")
        self.db.conn.commit()
        with review.connect(self.root, self.db) as con:
            con.execute("UPDATE trash SET state='moving' WHERE image_id=1")
        calls = []
        real = Database.set_image_status

        def spy(self, image_id, status, expect=None):
            calls.append((int(image_id), status))
            return real(self, image_id, status, expect)

        with mock.patch.object(Database, 'set_image_status', spy):
            review.maintain(self.db, self.root, self.root)
        self.assertIn((1, 'trashed'), calls, 'M-31：maintain 对账未经 Database 写状态')
        self.assertEqual(self.db.get_image_full(1)['status'], 'trashed')


class MaintainUnlinkIsolationTests(_TempRepo):
    def _expire_with_one_failing_delete(self):
        real_unlink = Path.unlink
        blocked = self.root / 'recycle-bin' / '1' / 'original'

        def fake_unlink(self, *a, **k):
            if Path(self) == blocked:
                raise PermissionError(13, 'NAS read-only', str(self))
            return real_unlink(self, *a, **k)

        review.recycle(self.db, self.root, self.root, 1)
        review.recycle(self.db, self.root, self.root, 2)
        with mock.patch.object(Path, 'unlink', fake_unlink):
            out = review.maintain(self.db, self.root, self.root,
                                  now=review.time.time() + 8 * 86400)
        return out

    def test_one_failure_does_not_abort_the_round(self):
        out = self._expire_with_one_failing_delete()
        self.assertEqual(out['deferred'], 1)
        # 第 2 张照常过期删除，不被第 1 张的失败拖住
        self.assertFalse((self.root / 'recycle-bin' / '2' / 'original').exists(),
                         'M-31：一张 unlink 失败中止了整轮维护')
        self.assertEqual(self._trash_state(2), 'expired')

    def test_failed_row_deferred_not_forged(self):
        self._expire_with_one_failing_delete()
        # 文件还在 → 状态必须留在 expiring（下轮重试），不得伪造成 expired
        self.assertTrue((self.root / 'recycle-bin' / '1' / 'original').exists())
        self.assertEqual(self._trash_state(1), 'expiring')

    def test_control_all_deletes_succeed(self):
        # 非空判定：不注入失败时两张都该过期（否则上面两条可能只是没跑到）
        review.recycle(self.db, self.root, self.root, 1)
        review.recycle(self.db, self.root, self.root, 2)
        out = review.maintain(self.db, self.root, self.root,
                              now=review.time.time() + 8 * 86400)
        self.assertEqual(out['deferred'], 0)
        self.assertEqual(self._trash_state(1), 'expired')
        self.assertEqual(self._trash_state(2), 'expired')
        self.assertFalse((self.root / 'recycle-bin' / '1' / 'original').exists())


class JunkDecisionOrderTests(unittest.TestCase):
    SCANNED_AT = '2026-11-01 08:00:00'

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db = Database(self.root / 'collector.db')
        self.db.save_image_and_mark_processed(
            category='test', channel_key='c', channel_title='c', message_id=1,
            message_date=None, file_path='1.jpg', sha256='s1',
            phash=None, dhash=None, width=1, height=1, size_bytes=1)
        (self.root / '1.jpg').write_bytes(b'junk')
        self.db.upsert_junk_review(1, '1.jpg', 2, 0.5, ['ad'], self.SCANNED_AT)
        junk_detect.save_scan(self.root, {
            'items': [{'id': 1, 'file_path': '1.jpg', 'status': 'pending'}],
            'scanned_at': self.SCANNED_AT, 'total': 1, 'scanned': 1})

    def tearDown(self):
        review.close_cached_connections()
        self.db.close()
        self.tmp.cleanup()

    def _delete(self, recycle_impl):
        with mock.patch.object(review, 'recycle', recycle_impl):
            return junk_detect.delete_junk_items(
                self.db, self.root, self.root, [1], log=None)

    def test_decision_is_written_before_the_move(self):
        original = review.recycle  # 先取原函数，patch 之后 review.recycle 已是桩
        seen = {}

        def spy(db, library_dir, data_dir, image_id):
            # 决策必须已经先行；文件此时应仍在原位
            seen['status'] = self.db.get_junk_decision(image_id)[0]
            seen['file'] = (self.root / '1.jpg').exists()
            return original(db, library_dir, data_dir, image_id)

        ok, failed = self._delete(spy)
        self.assertEqual((ok, failed), (1, []))
        self.assertEqual(seen['status'], 'deleted', 'M-30：决策未先于文件移动写入')
        self.assertTrue(seen['file'], 'M-30：判定顺序仍是先移文件（原位文件已消失）')
        self.assertEqual(self.db.get_junk_decision(1)[0], 'deleted')
        self.assertTrue((self.root / 'recycle-bin' / '1' / 'original').is_file())

    def test_failed_move_restores_previous_decision(self):
        seen = {}

        def boom(db, library_dir, data_dir, image_id):
            # 先断言决策确实已写成 deleted，否则「回滚成功」可能只是因为从没写过
            seen['status'] = self.db.get_junk_decision(image_id)[0]
            raise ValueError('回收站已有该图片，请先恢复')

        ok, failed = self._delete(boom)
        self.assertEqual(seen['status'], 'deleted', 'M-30：移动时决策尚未先行')
        self.assertEqual(ok, 0)
        self.assertEqual(failed[0][0], 1)
        # 按原值回滚：状态回到 pending，scanned_at 不能被抹成空串
        self.assertEqual(self.db.get_junk_decision(1), ('pending', self.SCANNED_AT),
                         'M-30：失败后决策未回滚（或回滚时丢了时间戳）')
        self.assertTrue((self.root / '1.jpg').is_file())

    def test_control_plain_recycle_succeeds(self):
        ok, failed = self._delete(review.recycle)
        self.assertEqual((ok, failed), (1, []))


if __name__ == '__main__':
    unittest.main()
